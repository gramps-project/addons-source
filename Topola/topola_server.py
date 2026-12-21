"""HTTP server serving data for the Topola application."""

from hashlib import md5
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from mimetypes import guess_type
import os
from os.path import splitext
from tempfile import mkstemp
from threading import Thread, Lock

from gramps.gui.user import User
from gramps.plugins.export.exportgedcom import GedcomWriter


class _TopolaHTTPServer(ThreadingHTTPServer):
    """Multi-threaded HTTP server with a larger listen backlog for bursts of
    concurrent image requests from the browser."""

    request_queue_size = 128
    daemon_threads = True


class TopolaServer(Thread):
    """Server serving the Gramps database in GEDCOM format.

    This class is used as a singleton.
    """

    def __init__(self, port):
        Thread.__init__(self)
        self.port = port
        self.daemon = True
        self.lock = Lock()
        self.file_map = {}

    def set_database(self, database):
        """Takes a snapshot of the database as a GEDCOM file.

        Note that this call may take some time to generate the GEDCOM file.
        """

        # Export GEDCOM to a temporary file.
        exported_fd, exported_file = mkstemp()
        os.close(exported_fd)
        ged_writer = GedcomWriter(database, User())
        ged_writer.write_gedcom_file(exported_file)

        # Postprocess the exported file replacing referenced files with links
        # back to Gramps that will read these files.
        with open(exported_file, 'r', encoding='utf-8') as f:
            content = f.readlines()

        gedcom_fd, gedcom_path = mkstemp()
        os.close(gedcom_fd)
        # Store all served files in a map from requested URL path to path on
        # disk.
        file_map = {'/': gedcom_path}
        with open(gedcom_path, 'w', encoding='utf-8') as gedcom_file:
            for line in content:
                if line.startswith('1 FILE'):
                    file_name = line[6:].strip()
                    # Don't replace web links.
                    if not (
                        file_name.startswith('http://')
                        or file_name.startswith('https://')
                    ):
                        # Use hash instead of file path to avoid encoding problems.
                        file_hash = md5(file_name.encode()).hexdigest()
                        # Preserve file extension.
                        extension = splitext(file_name)[1]
                        remote_name = '/file/{}{}'.format(file_hash, extension)
                        file_map[remote_name] = file_name
                        line = '1 FILE http://127.0.0.1:{}{}\n'.format(
                            self.port, remote_name
                        )
                gedcom_file.write(line)

        # Replace the file map in a thread-safe way.
        with self.lock:
            self.file_map = file_map

    def run(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def _send_empty(self, status):
                self.send_response(status)
                self.send_header('Access-Control-Allow-Origin', 'https://pewu.github.io')
                self.send_header('Content-Length', '0')
                self.end_headers()

            def do_GET(self):
                """Serves the GEDCOM file and referenced files."""
                # Take the file map in a thread-safe way.
                with server.lock:
                    file_map = server.file_map

                path = self.path.split('?', 1)[0]

                # Return 404 if a file is not known.
                if path not in file_map:
                    self._send_empty(404)
                    return

                file_path = file_map[path]
                try:
                    with open(file_path, 'rb') as f:
                        content = f.read()
                except FileNotFoundError:
                    self._send_empty(404)
                    return
                except OSError:
                    self._send_empty(500)
                    return

                if path == '/':
                    content_type = 'text/plain; charset=utf-8'
                    cache_control = 'no-store'
                else:
                    content_type = (
                        guess_type(file_path)[0] or 'application/octet-stream'
                    )
                    cache_control = 'private, max-age=3600'

                # Respond with the file contents.
                self.send_response(200)
                self.send_header('Access-Control-Allow-Origin', 'https://pewu.github.io')
                self.send_header('Content-Type', content_type)
                self.send_header('Cache-Control', cache_control)
                self.send_header('Content-Length', str(len(content)))
                self.end_headers()
                try:
                    self.wfile.write(content)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        # Bind to the local address only.
        server_address = ('127.0.0.1', self.port)
        httpd = _TopolaHTTPServer(server_address, Handler)
        httpd.serve_forever()
