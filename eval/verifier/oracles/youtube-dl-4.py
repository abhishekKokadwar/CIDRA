from youtube_dl.jsinterp import JSInterpreter


def test_no_argument_call_in_product():
    js = JSInterpreter("function factor(){return 7;} function area(n){return n*factor();}")
    assert js.call_function("area", 6) == 42


def test_no_argument_and_single_argument_calls():
    js = JSInterpreter("function x(){return 8;} function inc(a){return a+1;} function y(){return inc(2)+x();}")
    assert js.call_function("y") == 11
