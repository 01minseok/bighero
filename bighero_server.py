"""Serve the bighero site and its data snapshots from a local SQLite database."""

import argparse
from contextlib import closing
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import os
from pathlib import Path
import sqlite3
from urllib.parse import unquote, urlsplit


LOCAL = Path(__file__).resolve().parent / '.local'
SOURCE = Path(os.environ.get('BIGHERO_SOURCE', LOCAL / 'bighero-source')).resolve()
DATABASE = LOCAL / 'bighero.sqlite3'
DATA_FILES = (
    'best_lineups.js',
    'futures_prediction_2027.js',
    'kbo_database.js',
    'kbo_futures_database.js',
    'prediction_2027.js',
    'prospect_database.js',
    'six_axis.js',
)


def import_data():
    snapshots = [(name, (SOURCE / name).read_bytes()) for name in DATA_FILES]
    if any(not content.strip() for _, content in snapshots):
        raise ValueError('A bighero data file is empty.')
    LOCAL.mkdir(exist_ok=True)
    with closing(sqlite3.connect(DATABASE)) as db, db:
        db.execute('BEGIN')
        db.execute('CREATE TABLE IF NOT EXISTS datasets (name TEXT PRIMARY KEY, content BLOB NOT NULL)')
        db.execute('DELETE FROM datasets')
        db.executemany('INSERT INTO datasets VALUES (?, ?)', snapshots)
        stored = db.execute('SELECT name, content FROM datasets ORDER BY name').fetchall()
        if stored != sorted(snapshots):
            raise RuntimeError('Imported data does not match the source.')


class Handler(SimpleHTTPRequestHandler):
    def send_head(self):
        path = unquote(urlsplit(self.path).path)
        if path == '/':
            path = '/index.html'
        name = path.removeprefix('/')
        if name in DATA_FILES:
            with closing(sqlite3.connect(DATABASE.as_uri() + '?mode=ro', uri=True)) as db:
                row = db.execute('SELECT content FROM datasets WHERE name = ?', (name,)).fetchone()
            if row is None:
                self.send_error(500, 'Dataset unavailable')
                return None
            self.send_response(200)
            self.send_header('Content-Type', 'application/javascript; charset=utf-8')
            self.send_header('Content-Length', str(len(row[0])))
            self.send_header('Cache-Control', 'no-cache')
            self.end_headers()
            return BytesIO(row[0])

        file = SOURCE / name
        if file.parent != SOURCE or file.suffix not in {'.html', '.js'} or not file.is_file():
            self.send_error(404)
            return None
        return super().send_head()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--import-data', action='store_true', help='Import the current checkout and exit')
    args = parser.parse_args()
    if args.import_data:
        import_data()
        print(f'Imported {len(DATA_FILES)} datasets into {DATABASE}')
        return
    with closing(sqlite3.connect(DATABASE.as_uri() + '?mode=ro', uri=True)) as db:
        names = {row[0] for row in db.execute('SELECT name FROM datasets')}
    if names != set(DATA_FILES):
        raise RuntimeError('Run with --import-data before starting the server.')
    handler = partial(Handler, directory=SOURCE)
    host = os.environ.get('BIGHERO_HOST', '127.0.0.1')
    port = int(os.environ.get('PORT', '8000'))
    with ThreadingHTTPServer((host, port), handler) as server:
        print(f'Listening on {host}:{port}', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()

