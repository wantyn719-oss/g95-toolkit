"""Build G95WizardSetup.exe (requires dist/G95Wizard/ folder already built)."""
import os, shutil
import PyInstaller.__main__

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
app_dir = os.path.join(HERE, "dist", "G95Wizard")
app_exe = os.path.join(app_dir, "G95Wizard.exe")
if not os.path.isfile(app_exe):
    raise SystemExit("build dist/G95Wizard/G95Wizard.exe first (onedir build)")
payload = os.path.join(HERE, "payload")
payload_app = os.path.join(payload, "G95Wizard")
os.makedirs(payload, exist_ok=True)
if os.path.isdir(payload_app):
    shutil.rmtree(payload_app)
elif os.path.isfile(payload_app):
    os.remove(payload_app)
shutil.copytree(app_dir, payload_app)
PyInstaller.__main__.run([
    "G95WizardSetup.spec", "--noconfirm",
    "--distpath=dist", "--workpath=build_setup",
])
print("built dist/G95WizardSetup.exe")
