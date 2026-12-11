import signal
import sys
import threading
import time

from linux_modem_control.launch import LaunchSpec
from linux_modem_control.process import ManagedProcess


def run(code, **kw):
    lines, done = [], threading.Event()
    codes = []
    p = ManagedProcess()
    p.start(LaunchSpec(sys.executable, ["-u", "-c", code], kw.get("env")), lines.append, lambda c: (codes.append(c), done.set()))
    return p, lines, codes, done


def test_streams_lines_and_reports_exit():
    p, lines, codes, done = run("import sys; print('one'); print('two', file=sys.stderr); sys.stdout.write('partial'); sys.exit(3)")
    assert done.wait(5)
    assert lines == ["one", "two", "partial"] and codes == [3]
    assert not p.is_running


def test_environment_is_merged():
    p, lines, codes, done = run("import os; print(os.environ['LMC_X'], 'HOME' in os.environ)", env={"LMC_X": "yes"})
    assert done.wait(5) and lines == ["yes True"]


def test_stop_sends_sigterm():
    p, lines, codes, done = run("import time; print('up', flush=True); time.sleep(60)")
    for _ in range(100):
        if lines:
            break
        time.sleep(0.05)
    assert p.is_running and p.pid > 0
    p.stop(grace=5)
    assert done.wait(5) and codes == [-signal.SIGTERM]


def test_stop_escalates_to_sigkill():
    p, lines, codes, done = run("import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('up', flush=True); time.sleep(60)")
    for _ in range(100):
        if lines:
            break
        time.sleep(0.05)
    p.stop(grace=0.3)
    assert done.wait(5) and codes == [-signal.SIGKILL]


def test_interrupt_sends_sigint_first():
    p, lines, codes, done = run("import time\ntry:\n    print('up', flush=True); time.sleep(60)\nexcept KeyboardInterrupt:\n    print('released ptt', flush=True)")
    for _ in range(100):
        if lines:
            break
        time.sleep(0.05)
    p.interrupt(grace=5)
    assert done.wait(5) and "released ptt" in lines


def test_signalling_a_finished_process_is_harmless():
    p, lines, codes, done = run("pass")
    assert done.wait(5)
    p.stop()
    p.interrupt()
    assert ManagedProcess().pid == -1
