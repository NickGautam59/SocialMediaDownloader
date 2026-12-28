"""Run pinned gallery-dl with streaming JSON lines, including child extractors."""
from __future__ import annotations

import sys

def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    import gallery_dl
    from gallery_dl import job, util
    from .core import platform_for

    class StreamingDataJob(job.DataJob):
        # Resolved Facebook album jobs receive file=None in gallery-dl
        # 1.32.23. Send their JSON lines to the same stdout as the parent.
        def out(self, msg):
            sys.stdout.write(util.json_dumps(msg) + "\n")
            sys.stdout.flush()

        def handle_queue_resolve(self, url, kwdict):
            try:
                if platform_for(url) != "facebook":
                    return super().handle_queue(url, kwdict)
            except ValueError:
                return super().handle_queue(url, kwdict)
            return super().handle_queue_resolve(url, kwdict)

        def run(self):
            status = super().run()
            if self.exception is not None:
                # Upstream DataJob collects errors but doesn't emit them in
                # JSONL mode. Report the class, never private URLs/cookies.
                self.out((-1, {"error": type(self.exception).__name__}))
            return status

    job.DataJob = StreamingDataJob
    return gallery_dl.main()

if __name__ == "__main__":
    raise SystemExit(main())
