import json, os, subprocess, sys, tempfile, unittest, hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
T=ROOT/"kimi-plugin/assets/template"
class OptionalModulesTests(unittest.TestCase):
    def test_manifest_and_skill_files(self):
        data=json.loads((T/"release-manifest.json").read_text(encoding="utf-8"))
        for desc in data["optionalModules"].values():
            self.assertFalse(desc["hostVerified"])
            self.assertTrue((T/desc["entry"]).is_file())
        for slug in ("memory-recall","proton-mail"):
            a=T/"skills"/slug/"SKILL.md";b=ROOT/"kimi-plugin/skills"/slug/"SKILL.md"
            self.assertEqual(a.read_bytes(),b.read_bytes())
            self.assertIn("name: "+slug,a.read_text(encoding="utf-8"))
        mail=(T/"skills/proton-mail/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("https://mail.proton.me/",mail)
        self.assertIn("not a mail connector",mail)
        self.assertIn("Send only with explicit current authorization",mail)
        self.assertIn("Never bypass verification",mail)
    def test_license_identity_and_references(self):
        root_license=(ROOT/"LICENSE").read_bytes()
        self.assertEqual(root_license,(T/"LICENSE").read_bytes())
        s=root_license.decode("utf-8")
        self.assertIn("LicenseRef-ArborRelay-MITNC-Combined-1.0",s)
        self.assertIn("Unconditionally Excluded Party",s)
        self.assertIn("Asymmetric Research Restriction",s)
        self.assertIn("Asymmetric VIP Gating",s)
        self.assertIn("are reference texts only; they do not independently license ArborRelay",s)
        for version in ("1.0","1.1"):
            p=f"licenses/MITNC-{version}-reference.txt"
            self.assertEqual((ROOT/p).read_bytes(),(T/p).read_bytes())
    def test_memory_cli_restart_and_no_access_expansion(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);db=p/"memory.sqlite";manifest=p/"manifest.json"
            source="synthetic subscription handoff"
            data={"schema":1,"scope":"example_task","revision":"a"*40,"previous_revision":None,"records":[
                {"id":"sample","room":"subscription","kind":"handoff","status":"active","role":"artifact","text":source,"source_path":"1_Example/HANDOFF.md","source_anchor":"section:example","source_sha256":hashlib.sha256(source.encode()).hexdigest(),"timestamp":"2026-01-01T00:00:00Z"}]}
            manifest.write_text(json.dumps(data),encoding="utf-8")
            def invoke(*args):
                result=subprocess.run([sys.executable,"-B",str(T/"memory/memory_index.py"),"--db",str(db),*map(str,args)],check=True,capture_output=True,text=True)
                return json.loads(result.stdout)
            self.assertEqual(invoke("refresh",manifest)["status"],"updated")
            self.assertEqual(invoke("refresh",manifest)["status"],"unchanged")
            self.assertEqual(invoke("recall","--scope","example_task","subscription")[0]["id"],"sample")
            self.assertEqual(invoke("recall","--scope","other_task","subscription"),[])
            self.assertEqual(invoke("handoff","--scope","example_task")[0]["source_anchor"],"section:example")
if __name__=="__main__":unittest.main()
