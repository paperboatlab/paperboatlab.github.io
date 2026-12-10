This folder is a Malachite hub exported as a site: one page per note, and the files they show.

Serve it with any static server, from any path, for example:

  python3 -m http.server --directory . 8000

then open http://localhost:8000/. Each page reads without script; reader.js adds search, folding and moving between
pages without a reload. Opening the pages from file:// shows them, but search needs a server.

Exported again, the folder is replaced (.malachite-site lists what the export wrote).
