"""Windows PowerShell 5.1 fault injection: child stderr must not erase exit receipts."""
from __future__ import annotations
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from selenium_pipeline.recovery_registry import lookup_mechanism

ROOT=Path(__file__).resolve().parents[1]
CONTROLLER=ROOT/"scripts/Run-Yoga6V12AutonomousController.ps1"


def powershell_executable():
    if os.name!="nt":
        raise unittest.SkipTest("Original protected controller is Windows-only")
    path=shutil.which("powershell.exe")
    if not path:raise unittest.SkipTest("Windows PowerShell 5.1 not available")
    return path


def launch(ps_source,root):
    command=Path(root)/"capture_proof.ps1"
    command.write_text(ps_source,encoding="utf8")
    return subprocess.run([powershell_executable(),"-NoProfile",
        "-NonInteractive","-File",str(command)],
        capture_output=True,timeout=40,text=True,
        encoding="utf-8",errors="replace")


def helper():
    text=CONTROLLER.read_text("utf8")
    a=text.index("# BEGIN_NATIVE_CAPTURE_V1")
    b=text.index("# END_NATIVE_CAPTURE_V1",a)+len("# END_NATIVE_CAPTURE_V1")
    return text[a:b]


class NativeStderrRecoveryTests(unittest.TestCase):
    def test_original_windows_stop_reproduces_premature_native_termination(self):
        with tempfile.TemporaryDirectory(prefix="mg_stderr_") as temp:
            child=Path(temp)/"child.ps1"
            child.write_text('[Console]::Error.WriteLine("MICROGEN_CHILD_STDERR"); exit 9',
                             encoding="utf8")
            ps="""
$ErrorActionPreference='Stop'
try {
  $received=@(& powershell.exe -NoProfile -NonInteractive -File '%s' 2>&1)
  Write-Output 'INCORRECT_EXIT_CODE_LOG_REACHED'
}catch{
  Write-Output 'ORIGINAL_NATIVE_STDERR_TERMINATION_REPRODUCED'
}
""" % child.as_posix()
            out=launch(ps,temp)
            self.assertEqual(out.returncode,0,out.stderr)
            self.assertIn("ORIGINAL_NATIVE_STDERR_TERMINATION_REPRODUCED",
                          out.stdout)
            self.assertNotIn("INCORRECT_EXIT_CODE_LOG_REACHED",out.stdout)
    def test_exact_helper_survives_native_child_stderr_under_stop(self):
        with tempfile.TemporaryDirectory(prefix="mg_stderr_") as temp:
            child=Path(temp)/"child.ps1"
            child.write_text('[Console]::Error.WriteLine("MICROGEN_CHILD_STDERR"); exit 9',
                             encoding="utf8")
            ps=helper()+"""
$ErrorActionPreference='Stop'
$info=Invoke-MicroGenNativeCapture {
  & powershell.exe -NoProfile -NonInteractive -File '%s'
}
if($info.Exit -ne 9){throw ('CHILD_EXIT_LOST='+$info.Exit)}
if((@($info.Lines) -join ' ') -notmatch 'MICROGEN_CHILD_STDERR'){
  throw 'NATIVE_ERROR_MESSAGE_MISSING'
}
if($ErrorActionPreference -cne 'Stop'){throw 'PARENT_STOP_NOT_RESTORED'}
Write-Output 'NATIVE_CAPTURE_EXIT_AND_STDERR_VERIFIED'
""" % child.as_posix()
            out=launch(ps,temp)
            self.assertEqual(out.returncode,0,out.stdout+"\n"+out.stderr)
            self.assertIn("NATIVE_CAPTURE_EXIT_AND_STDERR_VERIFIED",out.stdout)
    def test_clean_native_child_remains_success_and_restores_parent(self):
        with tempfile.TemporaryDirectory(prefix="mg_stderr_") as temp:
            child=Path(temp)/"good.ps1"
            child.write_text('Write-Output "CLEAN_SOURCE"; exit 0',encoding="utf8")
            ps=helper()+"""
$ErrorActionPreference='Stop'
$info=Invoke-MicroGenNativeCapture {
  & powershell.exe -NoProfile -NonInteractive -File '%s'
}
if($info.Exit -ne 0){throw ('CLEAN_EXIT_DRIFT='+$info.Exit)}
if((@($info.Lines) -join ' ') -notmatch 'CLEAN_SOURCE'){
  throw 'CLEAN_SOURCE_OUTPUT_LOST'
}
if($ErrorActionPreference -cne 'Stop'){throw 'STOP_DRIFT'}
Write-Output 'CLEAN_CAPTURE_VERIFIED'
""" % child.as_posix()
            out=launch(ps,temp)
            self.assertEqual(out.returncode,0,out.stdout+"\n"+out.stderr)
            self.assertIn("CLEAN_CAPTURE_VERIFIED",out.stdout)
    def test_original_scheduler_uses_helper_for_all_native_calls(self):
        text=CONTROLLER.read_text("utf8")
        for key in ("$mergeWitness=Invoke-MicroGenNativeCapture",
                    "$continuationWitness=Invoke-MicroGenNativeCapture",
                    "$zenoWitness=Invoke-MicroGenNativeCapture"):
            self.assertIn(key,text)
        self.assertNotIn("$continuation=@(& powershell.exe",text)
        self.assertIn("if($continuationExit -ne 0){exit $continuationExit}",text)
    def test_scheduler_repo_module_resolution_is_independent_of_windows_cwd(self):
        original=CONTROLLER.read_text("utf8")
        self.assertIn("Push-Location -LiteralPath $repo", original)
        self.assertIn("$mutex.Dispose()\n  Pop-Location", original)
        with tempfile.TemporaryDirectory(prefix="mg_workdir_") as temp:
            ps = """
$ErrorActionPreference='Stop'
$repo='%s'
Push-Location -LiteralPath $repo
try {
  & '%s' -B -c 'import selenium_pipeline.development_zeno_governor_v1'
  if($LASTEXITCODE -ne 0) { throw 'MODULE_NOT_FOUND_FROM_SCHEDULER_CWD' }
} finally { Pop-Location }
Write-Output 'MODULE_PATH_SCOPING_VERIFIED'
""" % (ROOT.as_posix(), shutil.which("python") or "python")
            out=launch(ps,temp)
            self.assertEqual(out.returncode,0,out.stdout+"\n"+out.stderr)
            self.assertIn("MODULE_PATH_SCOPING_VERIFIED",out.stdout)
    def test_windows_cwd_recovery_registered(self):
        self.assertEqual(lookup_mechanism(
            "yoga6_dev_code_supervisor",
            "YOGA6_TASK_SCHEDULER_MISSING_WORKING_DIRECTORY_FOR_PYTHON_MODULE"),
            "REPO_SCOPED_WORKING_DIRECTORY_FOR_CONTROLLER_MODULE_CALLS")

    def test_historical_failure_has_registered_reviewed_recovery(self):
        self.assertEqual(lookup_mechanism(
            "yoga6_dev_code_supervisor",
            "YOGA6_WINDOWS_POWERSHELL_NATIVE_STDERR_ABORTS_BEFORE_RECEIPT"),
            "SCOPED_NATIVE_STDERR_CAPTURE_PRESERVE_EXIT_AND_DURABLE_LOG")


if __name__=="__main__":unittest.main()
