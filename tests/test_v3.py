"""Offline regression tests using synthetic metadata and locally generated media."""
import io
import json
import sqlite3
from contextlib import closing
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from v3.core import (Asset, Archive, RangeSpec, destination, months_ago,
                     normalize_url, parse_date, range_preset, safe_name, select_assets)
from v3.engines import (EngineError, RateLimited, _run_json, _allowed_image,
                         check_image, download_image, gallery_command, parse_gallery,
                         scan_source)
from v3.__main__ import Progress, is_single, run_downloads, workflow

def item(key="a", post="p", day=date(2026, 12, 1), kind="image", platform="reddit",
         url="https://i.redd.it/example.jpg", legacy=""):
    return Asset(key, platform, post, kind, url, day, "demo", "jpg", legacy)

class CoreTests(unittest.TestCase):
    def test_urls(self):
        self.assertEqual(normalize_url("reddit.com/r/example/?utm_source=test"),
                         ("reddit", "https://www.reddit.com/r/example/new/"))
        self.assertEqual(normalize_url("https://reddit.com/u/example/")[1],
                         "https://www.reddit.com/user/example/submitted/?sort=new")
        for url in ("https://facebook.com.evil.example/post", "https://user@reddit.com/",
                    "http://reddit.com/r/example/", "https://reddit.com:333/"):
            with self.assertRaises(ValueError):
                normalize_url(url)
    def test_facebook_photo_collection_not_single(self):
        self.assertFalse(is_single("facebook", "https://www.facebook.com/demo/photos"))
        self.assertFalse(is_single("facebook", "https://www.facebook.com/demo/photos_albums"))
        self.assertTrue(is_single("facebook", "https://www.facebook.com/photo/?fbid=123"))
    def test_dates(self):
        self.assertEqual(months_ago(date(2024,5,31),3), date(2024,2,29))
        self.assertEqual(range_preset("4", date(2026,12,28)).start, date(2026,9,28))
        self.assertEqual(parse_date("2026-12-28T01:00:00+05:30"), date(2026,12,27))
        self.assertEqual(parse_date("20261228"), date(2026,12,28))
        self.assertIsNone(parse_date("bad"))
    def test_range_and_dedup(self):
        data = [item("a","p1"), item("a","p1"), item("b","p1"),
                item("c","p2",date(2026,11,30)), item("d","p3",None)]
        result, unknown = select_assets(data, "all", RangeSpec("Range", date(2026,12,1), date(2026,12,31)))
        self.assertEqual([a.key for a in result], ["a","b"])
        self.assertEqual(unknown, 1)
        self.assertEqual([a.key for a in select_assets(data,"all",RangeSpec("Latest",latest=1))[0]], ["a","b"])
        self.assertEqual(select_assets(data,"video",RangeSpec("All"))[0], [])
    def test_archive_and_missing_file(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            media = item()
            path = destination(root, media, "jpg")
            path.parent.mkdir(parents=True)
            path.write_bytes(b"synthetic")
            a = Archive(root)
            self.assertFalse(a.known(media))
            a.record(media,path)
            a.close()
            a = Archive(root)
            self.assertTrue(a.known(media))
            path.unlink()
            self.assertFalse(a.known(media))
            a.close()
    def test_legacy_facebook_archive(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root/"archive").mkdir()
            with closing(sqlite3.connect(root/"archive"/"downloads.sqlite3")) as db, db:
                db.execute("CREATE TABLE archive (entry TEXT PRIMARY KEY)")
                db.execute("INSERT INTO archive VALUES ('facebook123.jpg')")
            old = root/"downloads"/"facebook"/"test"/"123.jpg"
            old.parent.mkdir(parents=True)
            Image.new("RGB",(8,8),"blue").save(old,"JPEG")
            a = Archive(root)
            self.assertTrue(a.known(item("facebook:photo:123", platform="facebook", legacy="123")))
            self.assertFalse(a.known(item("facebook:photo:12", platform="facebook", legacy="12")))
            a.close()
    def test_windows_safe_name(self):
        self.assertEqual(safe_name("CON"), "_CON")
        self.assertNotIn("/", safe_name("../../bad"))

class EngineTests(unittest.TestCase):
    def test_gallery_manifest(self):
        records = [
            [2, {"id":"p"}],
            [3, "https://i.redd.it/a.jpg", {"category":"reddit","id":"p","extension":"jpg","num":1,"date":"2026-12-01","author":"a"}],
            [3, "https://i.redd.it/b.png", {"category":"reddit","id":"p","extension":"png","num":2}],
            [3, "ytdl:https://www.reddit.com/r/demo/comments/v1/", {"category":"reddit","id":"v1","extension":"mp4"}],
            [6, "https://external.example/image", {}],
            [-1, {"error":"test"}],
        ]
        scan = parse_gallery("reddit", records)
        self.assertEqual(len(scan.items),3)
        self.assertEqual([a.kind for a in scan.items],["image","image","video"])
        self.assertEqual(scan.ignored,1)
        self.assertTrue(scan.warnings)
    def test_facebook_image(self):
        scan = parse_gallery("facebook", [[3, "https://scontent.example.fbcdn.net/123.jpg",
                              {"id":"123","extension":"jpg","username":"page"}]])
        self.assertEqual(scan.items[0].key,"facebook:photo:123")
    def test_unauthorized_external(self):
        self.assertFalse(_allowed_image("https://i.redd.it.evil.com/test.jpg"))
        self.assertFalse(_allowed_image("https://user@i.redd.it/test.jpg"))
        self.assertEqual(parse_gallery("reddit", [[3,"https://evil.example/a.jpg",{"id":"p","extension":"jpg"}]]).ignored,1)
    def test_scan_command(self):
        command = gallery_command("reddit","https://www.reddit.com/r/demo/new/")
        self.assertIn("--dump-json", command)
        self.assertIn("extractor.reddit.videos=ytdl",command)
        self.assertNotIn("--cookies-from-browser",command)
        self.assertIn("--resolve-json", gallery_command("facebook", "https://www.facebook.com/demo"))
        self.assertIn("--cookies-from-browser", gallery_command("facebook", "https://www.facebook.com/demo","firefox"))
    def test_json_returncode_zero_can_still_error(self):
        with patch("v3.engines._run_json", return_value=([[-1,{"error":"blocked"}]],"")):
            with self.assertRaises(EngineError):
                scan_source("reddit","https://www.reddit.com/r/demo/")
    def test_rate_limit(self):
        with patch("v3.engines.subprocess.run", return_value=SimpleNamespace(returncode=1,stdout="",stderr="429 Too Many Requests")):
            with self.assertRaises(RateLimited):
                _run_json(["fake"])
    def test_image_bytes_preserved(self):
        data = io.BytesIO()
        Image.new("RGB",(13,7),"red").save(data,"PNG")
        payload = data.getvalue()
        class Response(io.BytesIO):
            headers = {"Content-Length": str(len(payload))}
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with patch("v3.engines.build_opener", return_value=SimpleNamespace(open=lambda *a,**k:Response(payload))):
                path, quality = download_image(root,item())
            self.assertEqual(quality,"13x7")
            self.assertEqual(path.suffix,".png")
            self.assertEqual(path.read_bytes(),payload)
    def test_video_adapter_success(self):
        from v3.engines import download_video
        media = item("reddit:video:p","p",kind="video",url="https://www.reddit.com/r/demo/comments/p/")
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            stage = root/"archive"/"v3-partials"/media.token
            stage.mkdir(parents=True)
            file = stage/"media.mp4"
            file.write_bytes(b"synthetic video fixture")
            proc = SimpleNamespace(stdout=io.StringIO("V3PROGRESS 50% 1MB/s 1s\n"+str(file)+"\n"),wait=lambda:0)
            probe = SimpleNamespace(stdout=json.dumps({"streams":[{"codec_type":"video","width":1920,"height":1080},{"codec_type":"audio"}]}))
            updates=[]
            with patch("v3.engines.video_tools_available",return_value=True), patch(
                "v3.engines.subprocess.Popen",return_value=proc) as launch, patch("v3.engines.subprocess.run",return_value=probe):
                output,quality=download_video(root,media,None,updates.append)
                self.assertIn("bestvideo*+bestaudio/best",launch.call_args.args[0])
            self.assertEqual(quality,"1920x1080, audio")
            self.assertEqual(output.read_bytes(),b"synthetic video fixture")
            self.assertTrue(updates)
    def test_video_no_ffmpeg(self):
        from v3.engines import download_video
        with patch("v3.engines.video_tools_available",return_value=False):
            with self.assertRaises(EngineError):
                download_video(Path("."),item(kind="video",url="https://www.reddit.com/r/demo/comments/p/"))
    def test_bad_image_not_archived(self):
        class Response(io.BytesIO):
            headers = {"Content-Length":"4"}
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with patch("v3.engines.build_opener",return_value=SimpleNamespace(open=lambda *a,**k:Response(b"oops"))), patch("v3.engines.time.sleep"):
                with self.assertRaises(EngineError):
                    download_image(root,item())
            self.assertFalse(list((root/"archive"/"v3-partials").glob("*.part")))

class WorkflowTests(unittest.TestCase):
    def test_direct_workflow_without_confirmation(self):
        with tempfile.TemporaryDirectory() as d:
            a = Archive(Path(d))
            with patch("builtins.input", side_effect=["https://www.reddit.com/r/demo/","2","0","7"]), patch(
                "v3.__main__.stream_assets", return_value=iter([item()])) as stream, patch(
                "v3.__main__.run_downloads", return_value=([],False)) as execute:
                workflow(a)
                execute.assert_called_once()
                self.assertEqual(stream.call_args.args[3].label, "All accessible media")
            a.close()

    def test_stream_download_starts_before_discovery_finishes(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            a = Archive(root)
            first,second = item("a"),item("b")
            paths = [destination(root,m,"jpg") for m in (first,second)]
            for p in paths:
                p.parent.mkdir(parents=True,exist_ok=True)
                p.write_bytes(b"test")
            def generator():
                yield first
                # This happens before the next item can be downloaded.
                self.assertTrue(a.known(first))
                yield second
            with patch("v3.__main__.download_image",side_effect=[(paths[0],"10x10"),(paths[1],"10x10")]):
                failed,stopped = run_downloads(a,generator(),None)
            self.assertEqual(failed,[])
            self.assertFalse(stopped)
            self.assertTrue(a.known(second))
            a.close()

    def test_stream_eligibility_dates_types_duplicates_and_latest(self):
        from v3.direct import eligible_items
        data=[item("a","first"),item("a","first"),item("b","first"),
              item("old","old",date(2025,1,1)),item("v","second",kind="video"),
              item("c","third"),item("d","fourth")]
        result=list(eligible_items(iter(data),"image",RangeSpec("window",date(2026,1,1),latest=2)))
        self.assertEqual([a.key for a in result],["a","b","c"])

    def test_stream_command_date_cutoff(self):
        from v3.direct import stream_command
        command=stream_command("facebook","https://www.facebook.com/demo/photos",date_after="2026-08-27")
        self.assertEqual(command[2],"v3.direct_worker")
        self.assertIn("output.jsonl=true",command)
        self.assertEqual(command[command.index("--date-after")+1],"2026-08-27")
        self.assertLess(command.index("--date-after"),command.index("--"))

    def test_stream_subprocess_emits_records_and_closes(self):
        import sys
        from v3.direct import iter_records
        source = "import json; print(json.dumps([3, 'test', {}]), flush=True); print(json.dumps([2, {}]), flush=True)"
        records = iter_records([sys.executable, "-c", source])
        self.assertEqual(next(records), [3,"test",{}])
        self.assertEqual(next(records), [2,{}])
        with self.assertRaises(StopIteration):
            next(records)

    def test_stream_worker_child_writes_stdout(self):
        import sys
        from v3 import direct_worker
        from contextlib import redirect_stdout
        class FakeJob:
            def __init__(self, url, parent=None, file=None, ensure_ascii=True, resolve=False):
                self.exception = None
                self.file = file
            def run(self):
                self.out([3,"fixture",{}])
                return 0
            def handle_queue(self, url, kwdict):
                self.out([6,url,kwdict])
        job=SimpleNamespace(DataJob=FakeJob)
        fake=SimpleNamespace(job=job, util=SimpleNamespace(json_dumps=json.dumps))
        def main():
            child=job.DataJob("https://www.facebook.com/test/photos",file=None)
            child.run()
            child.handle_queue_resolve("https://example.com/",{})
            return 0
        fake.main=main
        output=io.StringIO()
        with patch.dict(sys.modules,{"gallery_dl":fake}), redirect_stdout(output):
            self.assertEqual(direct_worker.main(),0)
        self.assertEqual([json.loads(line)[0] for line in output.getvalue().splitlines()],[3,6])

    def test_stream_partial_error_retains_completed_download(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            a=Archive(root)
            first=item("first")
            path=destination(root,first,"jpg")
            path.parent.mkdir(parents=True)
            path.write_bytes(b"test")
            def generator():
                yield first
                raise EngineError("synthetic extraction failure")
            with patch("v3.__main__.download_image", return_value=(path,"10x10")):
                failed,stopped=run_downloads(a,generator(),None)
            self.assertTrue(stopped)
            self.assertTrue(a.known(first))
            self.assertEqual(failed,[])
            a.close()
    def test_file_progress_and_archive_only_success(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            a = Archive(root)
            good,bad = item("a"),item("b")
            path = destination(root,good,"jpg")
            path.parent.mkdir(parents=True)
            path.write_bytes(b"test")
            with patch("v3.__main__.download_image", side_effect=[(path,"10x10"),EngineError("failed")]):
                failed,stopped = run_downloads(a,[good,bad],None)
            self.assertEqual(failed,[bad])
            self.assertFalse(stopped)
            self.assertTrue(a.known(good))
            self.assertFalse(a.known(bad))
            a.close()
    def test_progress_accounts_for_failures(self):
        p = Progress(10)
        p.ok,p.failed,p.skipped = 5,2,1
        self.assertEqual(p.processed,8)
        self.assertEqual(p.total-p.processed,2)

if __name__ == "__main__":
    unittest.main()
