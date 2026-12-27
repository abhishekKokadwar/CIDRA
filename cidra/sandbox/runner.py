"""Container execution. See docs/6_sandbox_spec.md §6.

The ONLY module that imports the Docker SDK. Every hard rule from §3 is enforced
here rather than left to callers:

  - never privileged, never mounts the docker socket, no host bind mounts
  - network ON iff step == "install"    (not a caller decision); a coding
    agent's container reaches only the model-key proxy (AgentNetwork)
  - mem / cpu / pids limits ALWAYS applied  (no override parameter exists)
  - every exec has a timeout
  - the container is destroyed in a finally block
  - no host secrets are passed in
  - LLM output arrives as `patch` (data), never as `command`
"""

import io
import json
import logging
import re
import tarfile
import threading
import time
import uuid
from pathlib import Path
from typing import Optional, Sequence

import docker
from docker.errors import DockerException, ImageNotFound, NotFound
from docker.models.containers import Container
from docker.models.networks import Network
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from cidra import config
from cidra.sandbox import declared_deps, keyproxy, limits, link_source
from cidra.state import SandboxResult, Step

log = logging.getLogger("cidra.sandbox")

# Run by Session.install in the install container; stdlib only (see link_source.py).
_LINK_SOURCE = Path(link_source.__file__).read_text(encoding="utf-8")

def _timeout(step: str) -> int:
    """Seconds a step may run. Test and verify runs take the configured timeout,
    read at call time so the dashboard's setting applies to the next run (G-19)."""
    return config.CONTAINER_TIMEOUT if step in ("test", "verify") else limits.TIMEOUTS[step]


_client: Optional[docker.DockerClient] = None


def client() -> docker.DockerClient:
    global _client
    if _client is None:
        _client = docker.from_env()
    return _client


def ensure_image(python: Optional[str] = None) -> str:
    """The image tag for this Python version, building it on first use, and again
    when it came from an older Dockerfile. Every version is the same Dockerfile on
    that version's digest-pinned base.
    """
    tag = limits.image_for(python)
    if not _current(tag):
        args = {}
        if python is not None and tag != limits.IMAGE:
            args["PYTHON_IMAGE"] = limits.PYTHON_IMAGES[python]
            if python in limits.TEST_TOOLS:
                args["TEST_TOOLS"] = limits.TEST_TOOLS[python]
        log.info("Building the sandbox image %s (about a minute, once)...", tag)
        client().images.build(path=str(Path(__file__).parent), tag=tag, rm=True, buildargs=args)
    return tag


def _current(tag: str) -> bool:
    """The image exists and was built from this version's Dockerfile."""
    try:
        return client().images.get(tag).labels.get(limits.REVISION_LABEL) == limits.IMAGE_REVISION
    except ImageNotFound:
        return False


def ensure_agent_image(python: Optional[str] = None) -> str:
    """The coding agent's image for this Python: its sandbox image plus Claude Code
    (Dockerfile.agent), built on first use."""
    base = ensure_image(python)
    tag = base.replace("cidra-sandbox:", "cidra-agent:")
    if not _current(tag):  # the label is inherited from the base
        client().images.build(path=str(Path(__file__).parent), dockerfile="Dockerfile.agent", tag=tag,
                              rm=True, buildargs={"BASE": base})
    return tag


def _create(network: str, image: str = limits.IMAGE, extra_env: Optional[dict] = None):
    """Every container in this module is created here, so the caps cannot be
    forgotten or overridden at a call site. No volumes, no binds, no privileged,
    no cap_add, no host env passthrough: `extra_env` is CIDRA's own settings for
    the container (an agent's proxy address), never a secret.
    """
    return client().containers.create(
        image=image,
        command="sleep infinity",
        network_mode=network,
        mem_limit=limits.MEM_LIMIT,
        memswap_limit=limits.MEMSWAP_LIMIT,
        cpu_quota=limits.CPU_QUOTA,
        cpu_period=limits.CPU_PERIOD,
        pids_limit=limits.PIDS_LIMIT,
        working_dir=limits.WORKDIR,
        environment={
            "PYTHONDONTWRITEBYTECODE": "1",
            "PIP_DISABLE_PIP_VERSION_CHECK": "1",
            # Packages installed by the install step live here.
            "PYTHONPATH": limits.SITE,
            "PATH": f"{limits.SITE}/bin:/usr/local/bin:/usr/bin:/bin",
            **(extra_env or {}),
        },
        security_opt=["no-new-privileges"],
        detach=True,
    )


def _tar_bytes(src: Path) -> bytes:
    """Pack a host directory for put_archive. Skips VCS and caches."""
    skip = {".git", "__pycache__", ".pytest_cache", ".venv", "node_modules"}
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for path in sorted(src.rglob("*")):
            if any(part in skip for part in path.relative_to(src).parts):
                continue
            info = tar.gettarinfo(str(path), arcname=str(path.relative_to(src).as_posix()))
            # Files land owned by the non-root container user.
            info.uid = info.gid = limits.UID
            info.uname = info.gname = limits.USER
            if info.issym():
                # A link header carries only its target, never the target's bytes.
                if Path(info.linkname).is_absolute() or not path.resolve().is_relative_to(src.resolve()):
                    raise ValueError(f"symlink leaves checkout: {info.name}")
                tar.addfile(info)
            elif info.isfile():
                data = path.read_bytes()
                # The container is Linux; a CRLF host checkout would make every
                # unified diff fail to apply. Normalise text on the way in.
                if b"\x00" not in data:
                    data = data.replace(b"\r\n", b"\n")
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
            elif info.isdir() or info.islnk():
                tar.addfile(info)
    return buf.getvalue()


def _tail(raw: bytes) -> str:
    text = raw.decode("utf-8", errors="replace")
    if len(text) <= limits.TAIL_BYTES:
        return text
    return "...[truncated]...\n" + text[-limits.TAIL_BYTES :]


def _install_tail(raw: bytes) -> str:
    """Preserve the version diagnostic even when pip prints a long build log after it."""
    tail = _tail(raw)
    if len(raw) > limits.TAIL_BYTES:
        match = re.search(rb"setuptools[-_]scm was unable to detect version", raw, re.I)
        if match and match.group().decode() not in tail:
            prefix = match.group().decode() + "\n...[truncated]...\n"
            return prefix + tail[-(limits.TAIL_BYTES - len(prefix)):]
    return tail


def _exec_with_timeout(container, cmd: list[str], timeout_s: int, workdir: str):
    """Run a command, killing the container if it overruns.

    The Docker SDK's exec_run has no timeout, so a watchdog kills the container
    out from under it — exec_run then returns and we report timed_out.
    """
    result: dict = {}

    def target():
        try:
            result["out"] = container.exec_run(
                cmd, workdir=workdir, user=limits.USER, demux=True
            )
        except Exception as e:  # container killed mid-exec
            result["err"] = e

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(timeout_s)

    if thread.is_alive():
        try:
            container.kill()
        except (DockerException, NotFound):
            pass
        thread.join(5)
        return None, b"", b"timed out"

    if "err" in result:
        return None, b"", str(result["err"]).encode()

    out = result["out"]
    stdout, stderr = out.output if isinstance(out.output, tuple) else (out.output, b"")
    return out.exit_code, stdout or b"", stderr or b""


def run_in_sandbox(
    step: Step,
    source_dir: Path,
    command: str,
    patch: Optional[str] = None,
    timeout_s: Optional[int] = None,
) -> SandboxResult:
    """Create a container, run one step, destroy it.

    `command` is CIDRA-authored and fixed. `patch` is the only LLM-supplied input
    and is written as a file, never executed as a command.

    Returns a SandboxResult even when the command fails or times out — a red test
    is a normal result, not an exception. Raises only on infrastructure failure.
    """
    timeout_s = timeout_s or _timeout(step)
    # Network is derived from the step, never chosen by the caller.
    network = "bridge" if step == "install" else "none"

    started = time.monotonic()
    container = None
    try:
        container = _create(network)
        container.start()

        # The image already has the user and an owned /work, so nothing here
        # ever runs as root.
        container.put_archive(limits.WORKDIR, _tar_bytes(source_dir))

        if patch is not None:
            # Data, not code: written to a file and applied by git, never evaluated.
            container.put_archive(limits.WORKDIR, _patch_tar(patch))
            # --ignore-whitespace tolerates CRLF from a Windows host checkout;
            # -p0/-p1 fallback covers diffs with and without the a/ b/ prefix.
            apply_cmd = (
                "git apply --ignore-whitespace --verbose /work/.cidra.patch || "
                "git apply -p0 --ignore-whitespace --verbose /work/.cidra.patch"
            )
            code, out, err = _exec_with_timeout(
                container, ["sh", "-c", apply_cmd], 60, limits.WORKDIR
            )
            if code != 0:
                return SandboxResult(
                    step=step,
                    exit_code=code if code is not None else 124,
                    stdout_tail=_tail(out),
                    stderr_tail=_tail(err) or "patch did not apply",
                    duration_s=time.monotonic() - started,
                    timed_out=code is None,
                )

        code, out, err = _exec_with_timeout(
            container, ["sh", "-c", command], timeout_s, limits.WORKDIR
        )
        return SandboxResult(
            step=step,
            exit_code=code if code is not None else 124,
            stdout_tail=_tail(out),
            stderr_tail=_tail(err),
            duration_s=time.monotonic() - started,
            timed_out=code is None,
        )
    finally:
        if container is not None:
            try:
                container.remove(force=True)
            except (DockerException, NotFound):
                pass


class Session:
    """One container across several steps. See docs/6_sandbox_spec.md §6.1.

    run_in_sandbox creates and destroys a container per call, so anything pip
    installed is gone by the next step. A session keeps one container alive so
    install -> test -> patch -> verify share a filesystem, which is what the
    graph's reproduce/fix/verify sequence actually needs.

    Network is still per-step: the container is created with network off, and
    only an "install" step is allowed to reach the outside. Because a live
    container cannot change networks, install runs in its own throwaway
    container and its site-packages are copied back in.

    Use as a context manager so the container is always destroyed.
    """

    def __init__(self, source_dir: Path, python: Optional[str] = None):
        self.source_dir = source_dir
        self.python = python  # a version in limits.PYTHON_IMAGES, else the default image
        self.image = limits.IMAGE
        self.image_id: Optional[str] = None
        self.container: Optional[Container] = None
        self.without: set[str] = set()  # test packages that cannot be installed here
        self._patched = False  # a diff is applied on top of the pristine tree

    def __enter__(self) -> "Session":
        self.image = ensure_image(self.python)
        self.image_id = client().images.get(self.image).id  # the exact image, for the evidence block
        # After SITE, so an installed copy still wins: an application that is not a package is
        # imported from the checkout, as `python -m pytest` would.
        self.container = box = _create("none", self.image, {
            "PYTHONPATH": f"{limits.SITE}:{limits.WORKDIR}:{limits.WORKDIR}/src"})
        try:
            box.start()
            box.put_archive(limits.WORKDIR, _tar_bytes(self.source_dir))
            code, out, err = _exec_with_timeout(
                box, ["cp", "-a", limits.WORKDIR, limits.PRISTINE], 120, limits.WORKDIR
            )
            if code != 0:
                raise RuntimeError(f"could not snapshot the checkout: {_tail(err or out)}")
        except BaseException:
            # Python calls __exit__ only after __enter__ succeeds.
            self.__exit__()
            raise
        return self

    def __exit__(self, *exc) -> None:
        if self.container is not None:
            try:
                self.container.remove(force=True)
            except (DockerException, NotFound):
                pass
            self.container = None

    @property
    def _box(self) -> Container:
        """The open container: using a session outside its `with` is a bug, said plainly."""
        if self.container is None:
            raise RuntimeError("sandbox session is not open")
        return self.container

    def install(self, command: str, patched: Sequence[str] = ()) -> SandboxResult:
        """Run the one network-enabled step, then copy its packages in.

        Deliberately a separate container: the session container never has
        network, so an LLM patch can never execute with egress. Packages are
        installed to a fixed --target, tarred out, and unpacked into the session,
        where SITE is added to PYTHONPATH by run().

        `patched` names the declarative dependency files (requirements.txt,
        pyproject.toml) a patch changed. Only those come from the patched tree: a
        build may run any Python file in the checkout, and patched code must
        never run where there is network.
        """
        started = time.monotonic()
        installer = None
        try:
            installer = _create(network="bridge", image=self.image)
            installer.start()
            # The checkout as it arrived, from the host: nothing that ran in the
            # session, and no patch, can have changed it.
            installer.put_archive(limits.WORKDIR, _tar_bytes(self.source_dir))
            changed = {path: self.read_file(f"{limits.WORKDIR}/{path}") for path in patched}
            for name, read in ((limits.TEST_DEPS, declared_deps.collect), (limits.PROJECT_DEPS, declared_deps.runtime),
                               (limits.LOCKED, declared_deps.locked)):
                if name in command:
                    listed = "".join(f"{r}\n" for r in read(self.source_dir, changed)
                                     if name != limits.TEST_DEPS or canonicalize_name(Requirement(r).name) not in self.without)
                    installer.put_archive("/tmp", _file_tar(Path(name).name, listed.encode()))
            for path, data in changed.items():
                if path.endswith(".py"):
                    continue  # noxfile.py is read above, and never run
                if data is None:  # the patch deleted it
                    _exec_with_timeout(installer, ["rm", "-f", "--", path], 60, limits.WORKDIR)
                    continue
                _exec_with_timeout(installer, ["mkdir", "-p", "--", str(Path(path).parent.as_posix())], 60, limits.WORKDIR)
                installer.put_archive(limits.WORKDIR, _file_tar(path, data))
            # Snapshot every name before the build can generate new files.
            manifest = "/tmp/cidra-checkout"
            snapshot = f"find . -printf '%P\\0' > {manifest} || exit 1"
            code, out, err = _exec_with_timeout(
                installer,
                ["sh", "-c", f"{snapshot}\n{command} --target {limits.SITE}"],
                limits.TIMEOUTS["install"],
                limits.WORKDIR,
            )
            if code != 0:
                return SandboxResult(
                    step="install",
                    exit_code=code if code is not None else 124,
                    stdout_tail=_install_tail(out),
                    stderr_tail=_install_tail(err),
                    duration_s=time.monotonic() - started,
                    timed_out=code is None,
                )
            # The project's own installed copy is the failing commit's code: link it back
            # to the checkout, so the tests import /work and a patch is what runs.
            link_code, linked, link_err = _exec_with_timeout(
                installer,
                ["python", "-c", _LINK_SOURCE, limits.SITE, limits.WORKDIR, manifest],
                60,
                limits.WORKDIR,
            )
            if link_code != 0:
                return SandboxResult(
                    step="install",
                    exit_code=link_code if link_code is not None else 124,
                    stdout_tail=_tail(out),
                    stderr_tail="could not point the installed project at the checkout: " + _tail(link_err),
                    duration_s=time.monotonic() - started,
                    timed_out=link_code is None,
                )
            if linked.strip():
                out += b"\nlinked to the checkout: " + linked.strip()
            try:
                blob = b"".join(installer.get_archive(limits.SITE)[0])
            except NotFound:
                blob = None  # the command installed nothing, so there is nothing to copy
        finally:
            if installer is not None:
                try:
                    installer.remove(force=True)
                except (DockerException, NotFound):
                    pass

        # Replace, not merge: packages from an earlier install (an earlier fix
        # attempt's dependency) must not linger and make a later attempt pass.
        _exec_with_timeout(self._box, ["rm", "-rf", limits.SITE], 60, limits.WORKDIR)
        # get_archive returns the directory itself, so unpack at its parent.
        if blob is not None:
            self._box.put_archive(str(Path(limits.SITE).parent.as_posix()), blob)
            # Files the build wrote inside the package. -n: the checkout's own files win.
            # Into the pristine copy too, so a later attempt starts with them.
            made = f"{limits.SITE}/{link_source.GENERATED}"
            _exec_with_timeout(self._box, ["sh", "-c", f"[ ! -d {made} ] || for to in {limits.WORKDIR} {limits.PRISTINE}; "
                                           f"do cp -rn {made}/. $to/; done"], 60, limits.WORKDIR)
        return SandboxResult(
            step="install",
            exit_code=0,
            stdout_tail=_tail(out),
            stderr_tail=_tail(err),
            duration_s=time.monotonic() - started,
            timed_out=False,
        )

    def run(self, step: Step, command: str, timeout_s: Optional[int] = None) -> SandboxResult:
        """Run a step in the shared container. Never has network."""
        if step == "install":
            raise ValueError("use Session.install(): the session container has no network")
        started = time.monotonic()
        code, out, err = _exec_with_timeout(
            self._box, ["sh", "-c", command], timeout_s or _timeout(step), limits.WORKDIR
        )
        return SandboxResult(
            step=step,
            exit_code=code if code is not None else 124,
            stdout_tail=_tail(out),
            stderr_tail=_tail(err),
            duration_s=time.monotonic() - started,
            timed_out=code is None,
        )

    def read_file(self, path: str, max_bytes: int = 25_000_000) -> Optional[bytes]:
        """Return the whole file (including b"" for an empty file).
        Return None for a missing, non-regular or oversized file.
        Copied out as an archive, so the output-tail limit of run() does not apply."""
        try:
            stream, stat = self._box.get_archive(path)
        except NotFound:
            return None
        if stat.get("size", 0) > max_bytes:
            return None
        with tarfile.open(fileobj=io.BytesIO(b"".join(stream))) as tar:
            member = tar.next()
            data = tar.extractfile(member) if member is not None and member.isfile() else None
            return data.read() if data is not None else None

    def apply_patch(self, patch: str) -> SandboxResult:
        """Apply an LLM diff as data. Never evaluated as a command.

        Every attempt starts from the checkout as it arrived: a diff an earlier
        attempt applied is removed first. Otherwise attempt 2 lands on top of
        attempt 1, verify_fix proves the two together green, and only attempt 2
        is published (KNOWN_GAPS G-15).
        """
        if self._patched:
            restore = self.run(
                "test",
                f"find {limits.WORKDIR} -mindepth 1 -delete && cp -a {limits.PRISTINE}/. {limits.WORKDIR}/",
                timeout_s=120,
            )
            if not restore.passed:
                return restore
            self._patched = False
        self._box.put_archive(limits.WORKDIR, _patch_tar(patch))
        result = self.run(
            "test",
            "git apply --ignore-whitespace --verbose /work/.cidra.patch || "
            "git apply -p0 --ignore-whitespace --verbose /work/.cidra.patch",
            timeout_s=60,
        )
        # git apply is all-or-nothing, so a failed apply leaves the tree pristine.
        self._patched = result.passed
        return result


class AgentNetwork:
    """A network whose only way out is the model-key proxy (ROADMAP M7).

    A coding agent's container joins this network instead of "none". The network
    is internal, so it has no route outside; its one other member is the proxy,
    which holds the model key and forwards model calls only (keyproxy.py). The key
    is in the proxy's environment, never in a container repository code runs in.

    Use as a context manager, and remove agent containers before it exits.
    """

    def __init__(self, key: str, upstream: str, auth: str = "x-api-key", max_requests: int = 50):
        self.key, self.upstream, self.auth, self.max_requests = key, upstream, auth, max_requests
        self.network: Optional[Network] = None
        self.proxy: Optional[Container] = None

    @property
    def name(self) -> str:
        if self.network is None:
            raise RuntimeError("the agent network is not open")
        return self.network.name

    @property
    def base_url(self) -> str:
        """Where an agent on this network sends its model calls."""
        return f"http://{limits.PROXY_HOST}:{keyproxy.PORT}"

    def __enter__(self) -> "AgentNetwork":
        self.network = network = client().networks.create(f"cidra-agent-{uuid.uuid4().hex[:12]}", driver="bridge",
                                                           internal=True)
        try:
            self.proxy = proxy = client().containers.create(
                image=limits.IMAGE,  # the default Python whatever the run's: the proxy is CIDRA's code
                command=["python", "/tmp/keyproxy.py"],
                network_mode="bridge",  # the proxy alone reaches the model endpoint
                mem_limit=limits.MEM_LIMIT,
                pids_limit=limits.PIDS_LIMIT,
                environment={"CIDRA_PROXY_KEY": self.key, "CIDRA_PROXY_UPSTREAM": self.upstream,
                             "CIDRA_PROXY_AUTH": self.auth, "CIDRA_PROXY_MAX_REQUESTS": str(self.max_requests)},
                security_opt=["no-new-privileges"],
                detach=True,
            )
            proxy.put_archive("/tmp", _file_tar("keyproxy.py", Path(keyproxy.__file__).read_bytes()))
            network.connect(proxy, aliases=[limits.PROXY_HOST])
            proxy.start()
            ready = "import socket; socket.create_connection(('127.0.0.1', %d), 1)" % keyproxy.PORT
            for _ in range(50):
                if proxy.exec_run(["python", "-c", ready]).exit_code == 0:
                    return self
                time.sleep(0.2)
            raise RuntimeError("the model-key proxy did not start")
        except BaseException:
            self.__exit__()
            raise

    def usage(self) -> list[dict]:
        """Token counts of each model call so far, as the proxy read them from the
        replies: CIDRA's own measure of what the agent spent."""
        if self.proxy is None:
            return []
        lines = self.proxy.logs(stdout=True, stderr=False).decode("utf-8", "replace").splitlines()
        return [json.loads(ln[len(keyproxy.USAGE_PREFIX):]) for ln in lines if ln.startswith(keyproxy.USAGE_PREFIX)]

    def __exit__(self, *exc) -> None:
        try:
            if self.proxy is not None:
                self.proxy.remove(force=True)
            if self.network is not None:
                self.network.remove()
        except (DockerException, NotFound):
            pass
        self.proxy = self.network = None


def _file_tar(name: str, data: bytes) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        info = tarfile.TarInfo(name)
        info.size = len(data)
        info.uid = info.gid = limits.UID
        tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _patch_tar(patch: str) -> bytes:
    return _file_tar(".cidra.patch", patch.encode())
