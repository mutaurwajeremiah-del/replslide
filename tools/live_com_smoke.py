"""Live PowerPoint end-to-end check through the real MainWindow (Windows only)."""
import sys, time, tempfile
from pathlib import Path
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
if "--log" in sys.argv:
    sys.stdout = open(REPO / "_shots" / "live_log.txt", "w", encoding="utf-8", buffering=1)
    sys.stderr = sys.stdout
from PySide6.QtWidgets import QApplication, QMessageBox
from application.workspace_controller import WorkspacePaths
from bootstrap import create_application

msgs = []
for n in ("information", "warning", "critical"):
    setattr(QMessageBox, n, staticmethod(lambda *a, _n=n, **k: (msgs.append((_n, a[2] if len(a) > 2 else "")), QMessageBox.StandardButton.Ok)[1]))

def pump(ms):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        QApplication.processEvents(); time.sleep(0.01)

def wait_for(pred, secs, label):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        pump(100)
        if pred(): return True
    print("TIMEOUT:", label); return False

tmp = Path(tempfile.mkdtemp(prefix="pw_live_"))
boot = create_application([], paths=WorkspacePaths(tmp/"c", tmp/"d", tmp/"ca", tmp/"l"), run_com_probe=True)
w = boot.window; w.resize(1366, 768); w.show(); pump(500)
w.home_view.btn_sample.click(); pump(1500)
ps = w.controller.presentation
def st(): return ps.view_state()
fixture = REPO / "tests" / "fixtures" / "pptx" / "F-B_chained_effects.pptx"
w.controller.attach_presentation_file(fixture)
wait_for(lambda: st().slide_count > 0, 40, "deck loads")
v = st(); print("after attach:", v.backend_mode, v.session_state, v.slide_count, "banner:", w.stage.lbl_cap.text())
w.btn_present.click()
wait_for(lambda: st().session_state.value == "running", 40, "show running")
v = st(); print("running:", v.backend_mode, v.session_state, v.window_mode, "slide", v.slide_index, "step", v.step_index, "/", v.step_count)
print("error:", v.error)
w.grab().save(str(REPO / "_shots" / "live_running.png"))
w.stage.btn_black.click(); pump(1000); print("blank black:", st().blank, st().error)
w.stage.btn_black.click(); pump(1000); print("unblank:", st().blank, st().error)
w.stage.btn_white.click(); pump(1000); print("blank white:", st().blank)
w.stage.btn_white.click(); pump(1000); print("unblank:", st().blank)
for i in range(2):
    w.stage.btn_next.click(); pump(1200)
    v = st(); print(f"next {i}: slide {v.slide_index} step {v.step_index}/{v.step_count} label={w.stage.lbl_position.text()!r} err={v.error}")
w.stage.btn_prev.click(); pump(1200); v = st(); print("prev:", v.slide_index, v.step_index, v.error)
w.stage.spin_goto.setValue(1); pump(1200); print("goto 1:", st().slide_index, st().error)
w.btn_present.click(); wait_for(lambda: st().session_state.value != "running", 30, "show ends")
print("ended mid-deck:", st().session_state, st().error, "present btn:", w.btn_present.text())
w.btn_present.click(); wait_for(lambda: st().session_state.value == "running", 30, "restart")
print("restart:", st().session_state, st().error)
for i in range(4):
    w.stage.btn_next.click(); pump(1000)
v = st(); print("past end:", v.session_state, v.end_of_show, w.stage.lbl_position.text(), v.error)
w.btn_present.click(); wait_for(lambda: st().session_state.value != "running", 30, "end after end")
print("ended after end:", st().session_state, st().error)
print("message boxes:", msgs)
w.close(); pump(1500); boot.uninstall_crash_hook()
