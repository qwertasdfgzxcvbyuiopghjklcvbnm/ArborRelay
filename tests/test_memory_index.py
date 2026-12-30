import copy, hashlib, os, sqlite3, tempfile, threading, unittest
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kimi-plugin/assets/template/memory'))
from memory_index import *

def record(i,text,*,room="design",kind="decision",status="active"):
    return dict(id=str(i),room=room,kind=kind,status=status,role="user",text=text,
        source_path="1_Codex/conversation.json",source_anchor=f"message:{i}",
        source_sha256=hashlib.sha256(text.encode()).hexdigest(),timestamp="2026-12-31T01:02:03+08:00")
def snapshot(scope,rev,records,previous=None):
    return dict(schema=1,scope=scope,revision=rev*40,previous_revision=previous*40 if previous else None,records=records)
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=str(Path(self.tmp.name)/"index.sqlite");self.db=open_db(self.path)
    def tearDown(self):self.db.close();self.tmp.cleanup()
    def start(self):
        self.m=snapshot("ArborRelay_test","a",[
            record(1,"订阅恢复 事务快照 cursor"),
            record(2,"待验证的订阅性能",status="unverified"),
            record(3,"旧的重试方案 cursor",status="superseded"),
            record(4,"渲染纹理纠正",room="visual",kind="handoff"),
        ])
        refresh(self.db,self.m)
    def test_scope_and_chinese(self):
        self.start();refresh(self.db,snapshot("other_test","b",[record(1,"订阅恢复 隔离秘密")]))
        ans=recall(self.db,"ArborRelay_test","订阅恢复")
        self.assertEqual([r["id"] for r in ans],["1"])
        self.assertTrue(all(r["scope"]=="ArborRelay_test" for r in ans))
        self.assertEqual(recall(self.db,"ArborRelay_test","隔离秘密"),[])
        self.assertEqual(recall(self.db,"ArborRelay_test","订阅恢复",room="visual"),[])
        self.assertEqual({r["id"] for r in recall(self.db,"ArborRelay_test","cursor",historical=True)},{"1","3"})
    def test_idempotent_and_cas(self):
        self.start();self.assertEqual(refresh(self.db,self.m)["status"],"unchanged")
        m=copy.deepcopy(self.m);m["records"][0]["text"]="冲突"
        with self.assertRaises(ValueError):refresh(self.db,m)
        with self.assertRaises(ValueError):refresh(self.db,snapshot("ArborRelay_test","b",[]))
        self.assertEqual(len(handoff(self.db,"ArborRelay_test")),2)
        refresh(self.db,snapshot("ArborRelay_test","b",[record(1,"新版本恢复")],"a"))
        self.assertFalse(recall(self.db,"ArborRelay_test","cursor",historical=True))
        self.assertEqual(recall(self.db,"ArborRelay_test","新版本")[0]["revision"],"b"*40)
    def test_validation_rollback(self):
        self.start()
        for replacement in (
            {"source_path":"../secret"},{"source_path":"/secret"},{"source_path":"C:/secret"},
            {"source_path":"folder\\secret"},{"id":""},{"role":"system"},{"status":"approved"},
            {"source_sha256":"oops"},{"timestamp":"2026-12-31"},{"text":" "},
        ):
            r=record(9,"合法记录");r.update(replacement)
            with self.assertRaises(ValueError):refresh(self.db,snapshot("ArborRelay_test","b",[r],"a"))
            self.assertEqual(self.db.execute("SELECT revision FROM snapshots WHERE scope='ArborRelay_test'").fetchone()[0],"a"*40)
        with self.assertRaises(ValueError):refresh(self.db,snapshot("ArborRelay_test","b",[record(9,"a"),record(9,"b")],"a"))
        self.assertEqual(len(handoff(self.db,"ArborRelay_test")),2)
    def test_literal_and_reopen(self):
        self.start();self.db.close();self.db=open_db(self.path)
        self.assertEqual(recall(self.db,"ArborRelay_test",'" OR * cursor')[0]["id"],"1")
        self.assertEqual(recall(self.db,"ArborRelay_test","***"),[])
        with self.assertRaises(ValueError):recall(self.db,"main","cursor")
        self.assertEqual(handoff(self.db,"ArborRelay_test")[0]["role"],"user")
    def test_concurrent_predecessor(self):
        self.start();barrier=threading.Barrier(2);results=[]
        def writer(rev):
            con=open_db(self.path);barrier.wait()
            try:results.append(refresh(con,snapshot("ArborRelay_test",rev,[record(1,rev)],"a"))["status"])
            except ValueError:results.append("stale")
            finally:con.close()
        t1=threading.Thread(target=writer,args=("b",));t2=threading.Thread(target=writer,args=("c",));t1.start();t2.start();t1.join();t2.join()
        self.assertEqual(sorted(results),["stale","updated"])
    def test_1000_agents_records_not_load_benchmark(self):
        for i in range(20):
            records=[record(j,f"task{i} unique{i} 订阅 agent{j}",room="project") for j in range(50)]
            refresh(self.db,snapshot(f"scope{i}","a",records))
        self.assertEqual(self.db.execute("SELECT count(*) FROM records").fetchone()[0],1000)
        for i in range(20):
            hits=recall(self.db,f"scope{i}",f"unique{i}",limit=50)
            self.assertEqual(len(hits),50)
            self.assertTrue(all(r["scope"]==f"scope{i}" for r in hits))
        # No claim that 1000 concurrent clients were tested.
    def test_transaction_rollback(self):
        self.start()
        self.db.execute("CREATE TRIGGER fail_insert BEFORE INSERT ON records WHEN NEW.id='9' BEGIN SELECT RAISE(ABORT,'test failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):refresh(self.db,snapshot("ArborRelay_test","b",[record(9,"new")],"a"))
        self.assertEqual(recall(self.db,"ArborRelay_test","cursor")[0]["revision"],"a"*40)
    def test_handoff_current_checkpoint_not_starved_by_constraint_history(self):
        rows=[record(i,f"constraint {i}",kind="constraint") for i in range(50)]
        rows += [record(50,"current checkpoint",kind="handoff"),
                 record(51,"pending",kind="open_question"),
                 record(52,"current decision",kind="decision"),
                 record(53,"verified evidence",kind="evidence")]
        rows[50]["timestamp"]="2026-12-31T12:00:00+08:00"
        refresh(self.db,snapshot("handoff_test","a",rows))
        for count in (1,5,20,54):
            hit=handoff(self.db,"handoff_test",count)
            self.assertEqual(len(hit),count)
            self.assertEqual(hit[0]["id"],"50")
            self.assertNotIn("kind_rank",hit[0])
            if count>=5:
                self.assertEqual({r["kind"] for r in hit[:5]},
                                 {"constraint","handoff","decision","open_question","evidence"})

    def test_same_commit_dedupe(self):
        self.start()
        m=copy.deepcopy(self.m);m["records"].reverse()
        self.assertEqual(refresh(self.db,m)["status"],"unchanged")
if __name__=="__main__":unittest.main(verbosity=2)
