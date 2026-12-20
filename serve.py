"""Preview _site on loopback. The montage chapter buttons need byte-range requests."""

import os
import re
import sys
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class PreviewHandler(SimpleHTTPRequestHandler):
    def send_head(self):
        path = Path(self.translate_path(self.path))
        request = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        if not (request and path.suffix == ".mp4" and path.is_file()):
            return super().send_head()

        size = path.stat().st_size
        start = int(request[1])
        end = min(int(request[2]) if request[2] else size - 1, size - 1)
        if start > end:
            self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
            self.send_header("Content-Range", f"bytes */{size}")
            self.end_headers()
            return None

        # A browser can request the metadata at the end before requesting a chapter.
        with path.open("rb") as stream:
            self.send_response(HTTPStatus.PARTIAL_CONTENT)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            if self.command == "GET":
                stream.seek(start)
                try:
                    self.wfile.write(stream.read(end - start + 1))
                except (ConnectionResetError, BrokenPipeError):
                    pass  # a seek or theme change cancelled the previous request
        return None


if __name__ == "__main__":
    os.chdir("_site")
    with ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), PreviewHandler) as server:
        server.serve_forever()
