"""SLIDE PANIC v1.0.1 - terminal action puzzle (Python 3, stdlib only)."""
import argparse
import os
import math
import shutil
import unicodedata
import sys
import time
import sqlite3
import uuid
from pathlib import Path
from contextlib import closing
from contextlib import contextmanager

SIZE = 5
TILE_SIZE = 5
TIME_LIMIT = 300
MIN_COLS = 80
MIN_ROWS = 40
DIFFICULTIES = {
    "EASY": 1.25,
    "NORMAL": 1.0,
    "HARD": 0.75,
    "EXPERT": 0.60,
    "VERY HARD": 0.50,
}
DEFAULT_DIFFICULTY = "NORMAL"
DIFFICULTY_KEYS = {str(i): name for i, name in enumerate(DIFFICULTIES, 1)}
SCORE_MULTIPLIERS = {name: i for i, name in enumerate(DIFFICULTIES, 1)}
FAST_STEP = 0.10
# Each map has one cross at the centre in its initial layout.
MAPS = {
    '1': {'name': 'STRAIGHT', 'start': (0, 0), 'board': (
        ('H', 'H', '.', 'V', 'G'),
        ('RD', 'LU', 'H', 'H', 'V'),
        ('RU', 'H', 'X', 'RD', 'LU'),
        ('RD', 'LD', 'V', 'V', 'RD'),
        ('RU', 'LU', 'RU', 'H', 'LU'),
    )},
    '2': {'name': 'TURN', 'start': (0, 0), 'board': (
        ('H', '.', 'RD', 'LU', 'G'),
        ('RD', 'LD', 'C', 'RD', 'V'),
        ('RU', 'RU', 'X', 'LD', 'LU'),
        ('RD', 'LD', 'V', 'V', 'RD'),
        ('RU', 'LU', 'RU', 'H', 'LU'),
    )},
    '3': {'name': 'CROSS ROUTE', 'start': (0, 2), 'board': (
        ('RD', 'LD', 'RD', 'C', '.'),
        ('V', 'V', 'V', 'RD', 'LD'),
        ('H', 'C', 'X', 'LU', 'V'),
        ('RU', 'LU', 'V', 'H', 'RD'),
        ('H', 'RU', 'H', 'LD', 'G'),
    )},
}
DEFAULT_MAP = '1'
FIXED_TILES = {'C', 'G'}
DIR = {'U': (0, -1), 'D': (0, 1), 'L': (-1, 0), 'R': (1, 0)}
OPPOSITE = {'U': 'D', 'D': 'U', 'L': 'R', 'R': 'L'}
PORTS = {'H': 'LR', 'V': 'UD', 'RD': 'RD', 'LD': 'LD',
         'RU': 'RU', 'LU': 'LU', 'G': 'L', 'C': 'LR', 'X': 'UDLR', '.': ''}
PATTERNS = {
    'H': ('     ', '     ', '─────', '     ', '     '),
    'V': ('  │  ', '  │  ', '  │  ', '  │  ', '  │  '),
    'RD': ('     ', '     ', '  ┌──', '  │  ', '  │  '),
    'LD': ('     ', '     ', '──┐  ', '  │  ', '  │  '),
    'RU': ('  │  ', '  │  ', '  └──', '     ', '     '),
    'LU': ('  │  ', '  │  ', '──┘  ', '     ', '     '),
    'X': ('  │  ', '  │  ', '──┼──', '  │  ', '  │  '),
    'G': ('     ', ' GOAL', '──G  ', '     ', '     '),
    'C': ('     ', ' CP  ', '─────', '     ', '     '),
    '.': ('     ', '     ', '  +  ', '     ', '     '),
}
RESET = '\x1b[0m'
SCORE_PATH = Path(__file__).resolve().with_name('slide_panic_scores.db')


def inside(x, y):
    return 0 <= x < SIZE and 0 <= y < SIZE


class Game:
    def __init__(self, difficulty=DEFAULT_DIFFICULTY, map_id=DEFAULT_MAP):
        self.difficulty = difficulty
        self.map_id = map_id
        self.board = [list(row) for row in MAPS[map_id]['board']]
        self.empty = next((x, y) for y, row in enumerate(self.board)
                          for x, tile in enumerate(row) if tile == '.')
        self.checkpoints = {(x, y) for y, row in enumerate(self.board)
                            for x, tile in enumerate(row) if tile == 'C'}
        self.visited = set()
        self.x, self.y = MAPS[map_id]['start']  # tile coordinates
        self.px, self.py = 0, 2  # coordinates inside the tile
        self.direction = 'R'
        self.moves = 0
        self.status = 'READY'
        self.started = None
        self.finished = None
        self.fast = False
        self.run_id = uuid.uuid4().hex

    @property
    def cp_passed(self):
        return self.checkpoints <= self.visited

    @property
    def step_seconds(self):
        return FAST_STEP if self.fast else DIFFICULTIES[self.difficulty]

    def toggle_fast(self):
        if self.status != 'RUNNING':
            return False
        self.fast = not self.fast
        return True

    @property
    def score(self):
        if self.status != 'CLEAR':
            return 0
        return math.floor(self.remaining(self.finished)) * SCORE_MULTIPLIERS[self.difficulty] * 10

    def set_difficulty(self, difficulty):
        if self.status != "READY":
            return False
        self.difficulty = difficulty
        return True

    def start(self, now):
        self.status = 'RUNNING'
        self.started = now

    def stop(self, status, now):
        self.status = status
        self.finished = now

    def remaining(self, now):
        if self.started is None:
            return TIME_LIMIT
        end = now if self.finished is None else self.finished
        return max(0, TIME_LIMIT - (end - self.started))

    def slide(self, direction):
        if self.status != 'RUNNING':
            return False
        ex, ey = self.empty
        dx, dy = DIR[direction]
        nx, ny = ex + dx, ey + dy
        if not inside(nx, ny) or self.board[ny][nx] in FIXED_TILES:
            return False
        self.board[ey][ex], self.board[ny][nx] = self.board[ny][nx], '.'
        if (self.x, self.y) == (nx, ny):
            self.x, self.y = ex, ey  # carry ball; keep local position/direction
        self.empty = (nx, ny)
        self.moves += 1
        return True

    def advance(self, now):
        if self.status != 'RUNNING':
            return
        if self.remaining(now) <= 0:
            self.stop('TIME UP', now)
            return
        tile = self.board[self.y][self.x]
        if (self.px, self.py) == (2, 2):
            if tile == 'G':
                self.stop('CLEAR' if self.cp_passed else 'CP MISSED', now)
                return
            entry = OPPOSITE[self.direction]
            if entry not in PORTS[tile]:
                self.stop('FALL', now)
                return
            if tile != 'X':  # cross is straight through, not a junction
                self.direction = next(d for d in PORTS[tile] if d != entry)
        dx, dy = DIR[self.direction]
        px, py = self.px + dx, self.py + dy
        if 0 <= px < TILE_SIZE and 0 <= py < TILE_SIZE:
            self.px, self.py = px, py
        else:
            x, y = self.x + dx, self.y + dy
            if (not inside(x, y) or self.direction not in PORTS[tile]
                    or OPPOSITE[self.direction] not in PORTS[self.board[y][x]]):
                self.stop('FALL', now)
                return
            self.x, self.y = x, y
            self.px, self.py = px % TILE_SIZE, py % TILE_SIZE
        if (self.px, self.py) == (2, 2):
            current = self.board[self.y][self.x]
            if current == 'C':
                self.visited.add((self.x, self.y))
            elif current == 'G':
                self.stop('CLEAR' if self.cp_passed else 'CP MISSED', now)

    def render(self, now, ascii_only=False, color=True):
        lines = [f'SLIDE PANIC v1.0.1   |   MAP {self.map_id}: {MAPS[self.map_id]["name"]}',
                 f'TIME {self.remaining(now):05.1f}/{TIME_LIMIT}s   MOVES {self.moves:03d}',
                 f'CP {len(self.visited)}/{len(self.checkpoints)}   GOAL {"OPEN" if self.cp_passed else "LOCKED"}',
                 f'LEVEL: {self.difficulty} x{SCORE_MULTIPLIERS[self.difficulty]}  STEP: {self.step_seconds:.2f}s  FF: {"ON" if self.fast else "OFF"}',
                 f'SCORE: {self.score:05d}  (clear bonus: remaining seconds x level x 10)']
        trans = str.maketrans('─│┌┐└┘┼●', '-|+++++o')
        for y, row in enumerate(self.board):
            for py in range(TILE_SIZE):
                parts = []
                for x, tile in enumerate(row):
                    bg = (24 if tile == '.' else
                          (22 if self.cp_passed else 235) if tile == 'G' else
                          (23 if (x, y) in self.visited else 54) if tile == 'C' else
                          (236 if (x+y)%2 else 238))
                    fg = (117 if tile == '.' else
                          (120 if self.cp_passed else 245) if tile == 'G' else
                          (87 if (x, y) in self.visited else 183) if tile == 'C' else 252)
                    pattern = PATTERNS[tile][py]
                    if py == 1 and tile == 'C':
                        cp_num = sorted(self.checkpoints, key=lambda p: (p[1], p[0])).index((x, y)) + 1
                        pattern = f' OK{cp_num} ' if (x, y) in self.visited else f' CP{cp_num} '
                    if py == 1 and tile == 'G' and not self.cp_passed:
                        pattern = 'LOCK '
                    for px, ch in enumerate(pattern):
                        is_ball = (x, y, px, py) == (self.x, self.y, self.px, self.py)
                        if is_ball:
                            ch = '●'
                        if ascii_only:
                            ch = ch.translate(trans)
                        # Two columns per cell: closer to a square in typical terminals.
                        if is_ball:
                            cell = ch + ' '
                        elif ch in ('─', '-', '┌', '└', '┼') or (ascii_only and ch == '+' and tile != '.'):
                            # For the strict ASCII variant, use original glyph to decide extension.
                            original = PATTERNS[tile][py][px]
                            cell = ch + (('-' if ascii_only else '─') if original in '─┌└┼' else ' ')
                        else:
                            cell = ch + ' '
                        if color:
                            parts.append(f'\x1b[38;5;{226 if is_ball else fg};48;5;{bg}m{cell}')
                        else:
                            parts.append(cell)
                lines.append(''.join(parts) + (RESET if color else ''))
        lines.extend(['', 'ARROWS / WASD : move empty space',
                      'SPACE : start   F : fast forward ON/OFF',
                      'R : restart   M : next map   P : scores   Q : quit',
                      '1 EASY / 2 NORMAL / 3 HARD / 4 EXPERT / 5 VERY HARD',
                      'CP and GOAL tiles are fixed.',
                      {'READY': 'READY - select level, then press SPACE',
                       'RUNNING': 'RUNNING - pass all CPs, then reach GOAL!' if self.checkpoints else 'RUNNING - reach GOAL!',
                       'CP MISSED': 'GAME OVER - reach all CPs before GOAL. R to retry.',
                       'FALL': 'GAME OVER - ball fell. R to retry.',
                       'TIME UP': 'GAME OVER - time up. R to retry.',
                       'CLEAR': (f'STAGE CLEAR! SCORE {self.score}  TIME {self.finished-self.started:.1f}s  R to retry.'
                                 if self.status == 'CLEAR' else '')}[self.status]])
        return '\n'.join(lines)


class ScoreStore:
    """Local clear records; one row per game, independent of the rendering loop."""
    def __init__(self, path=SCORE_PATH):
        self.path = path

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS scores (
                run_id TEXT PRIMARY KEY, map_id TEXT NOT NULL,
                difficulty TEXT NOT NULL, elapsed REAL NOT NULL,
                moves INTEGER NOT NULL, score INTEGER NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""")
            yield conn

    def record(self, game):
        if game.status != 'CLEAR':
            return False
        with self.connection() as conn:
            cursor = conn.execute("""INSERT OR IGNORE INTO scores
                (run_id, map_id, difficulty, elapsed, moves, score)
                VALUES (?, ?, ?, ?, ?, ?)""",
                (game.run_id, game.map_id, game.difficulty,
                 game.finished - game.started, game.moves, game.score))
            return cursor.rowcount == 1

    def top(self, map_id):
        with self.connection() as conn:
            return conn.execute("""SELECT difficulty, elapsed, moves, score
                FROM scores WHERE map_id = ?
                ORDER BY score DESC, elapsed ASC, moves ASC, created_at ASC, run_id ASC
                LIMIT 10""", (map_id,)).fetchall()


def score_screen(store, map_id, interactive=True):
    lines = [f'SLIDE PANIC v1.0.1 | HIGH SCORES | MAP {map_id}: {MAPS[map_id]["name"]}',
             '', ' RK  LEVEL          TIME(s)   MOVES      SCORE',
             '-----------------------------------------------']
    try:
        rows = store.top(map_id)
    except (sqlite3.Error, OSError) as exc:
        rows = []
        lines.append(f'Cannot read scores: {exc}')
    if not rows:
        lines.append('No clear records available.')
    for rank, (level, elapsed, moves, score) in enumerate(rows, 1):
        lines.append(f'{rank:3d}  {level:12s}  {elapsed:8.1f}  {moves:6d}  {score:9d}')
    if interactive:
        lines.extend(['', '1-3: select map   P/SPACE: return   Q: quit'])
    return '\n'.join(lines)


@contextmanager
def terminal():
    if os.name == 'nt':
        import ctypes
        kernel = ctypes.windll.kernel32
        from ctypes import wintypes
        kernel.GetStdHandle.argtypes = [wintypes.DWORD]
        kernel.GetStdHandle.restype = wintypes.HANDLE
        kernel.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        handle = kernel.GetStdHandle(-11)
        mode = wintypes.DWORD()
        if not kernel.GetConsoleMode(handle, ctypes.byref(mode)):
            raise RuntimeError('Run in a terminal, not the debug output panel.')
        if not kernel.SetConsoleMode(handle, mode.value | 0x0004):
            raise RuntimeError('This terminal does not support ANSI colors.')
        try:
            yield
        finally:
            sys.stdout.write(RESET + '\x1b[?25h\n')
            sys.stdout.flush()
            kernel.SetConsoleMode(handle, mode.value)
    else:
        import termios
        import tty
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        tty.setcbreak(fd)
        try:
            yield
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
            sys.stdout.write(RESET + '\x1b[?25h\n')
            sys.stdout.flush()


class Keyboard:
    def __init__(self):
        self.pending = b''

    def read(self):
        if os.name == 'nt':
            import msvcrt
            if not msvcrt.kbhit():
                return None
            key = msvcrt.getwch()
            if key in ('\x00', '\xe0'):
                return {'H':'U','P':'D','K':'L','M':'R'}.get(msvcrt.getwch())
        else:
            import select
            fd = sys.stdin.fileno()
            if select.select([fd], [], [], 0)[0]:
                self.pending += os.read(fd, 256)
            if not self.pending:
                return None
            if self.pending.startswith(b'\x1b'):
                if len(self.pending) < 3:
                    return None
                seq, self.pending = self.pending[:3], self.pending[3:]
                return {b'\x1b[A':'U',b'\x1b[B':'D',b'\x1b[D':'L',b'\x1b[C':'R'}.get(seq)
            # Read one complete UTF-8 character, including full-width input.
            first = self.pending[0]
            length = (1 if first < 128 else 2 if 194 <= first <= 223 else
                      3 if 224 <= first <= 239 else 4 if 240 <= first <= 244 else 1)
            if len(self.pending) < length:
                return None
            try:
                key = self.pending[:length].decode('utf-8')
            except UnicodeDecodeError:
                self.pending = self.pending[1:]
                return None
            self.pending = self.pending[length:]
        return normalize_key(key)


def normalize_key(key):
    key = unicodedata.normalize('NFKC', key).lower()
    if key in DIFFICULTY_KEYS:
        return key
    return {'w':'U','s':'D','a':'L','d':'R',' ':'START','f':'FAST','r':'RESET','m':'MAP','q':'QUIT','p':'SCORES'}.get(key)


def terminal_warning(cols, rows):
    if cols >= MIN_COLS and rows >= MIN_ROWS:
        return None
    lines = ['Terminal too small.',
             f'Current: {cols} x {rows}',
             f'Required: {MIN_COLS} x {MIN_ROWS}',
             'Enlarge the terminal to continue.',
             'Q: quit']
    return '\n'.join(line[:max(0, cols-1)] for line in lines[:max(0, rows-1)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ascii', action='store_true', help='use only ASCII characters')
    parser.add_argument('--preview', action='store_true', help='print the initial board without playing')
    parser.add_argument('--difficulty', choices=tuple(DIFFICULTIES), type=str.upper,
                        default=DEFAULT_DIFFICULTY, help='initial difficulty (default: NORMAL)')
    parser.add_argument('--map', choices=tuple(MAPS), default=DEFAULT_MAP, help='initial map (1-3)')
    parser.add_argument('--scores', action='store_true', help='print local ranking for selected map')
    args = parser.parse_args()
    store = ScoreStore()
    if args.scores:
        print(score_screen(store, args.map, interactive=False))
        return
    game = Game(args.difficulty, args.map)
    if args.preview:
        print(game.render(0, args.ascii, color=False))
        return
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        parser.error('Run in the VS Code terminal or Command Prompt.')
    keyboard = Keyboard()
    next_step = 0
    previous_frame = None
    score_map = None
    score_message = ''
    cached_score_map = None
    cached_score_frame = ''
    recorded_run = None
    paused_at = None
    with terminal():
        sys.stdout.write('\x1b[2J\x1b[H\x1b[?25l')
        try:
            while True:
                now = time.monotonic()
                cols, rows = shutil.get_terminal_size((MIN_COLS, MIN_ROWS))
                warning = terminal_warning(cols, rows)
                if warning is not None:
                    if paused_at is None:
                        paused_at = now
                        sys.stdout.write('\x1b[2J\x1b[H')
                        previous_frame = None
                    if keyboard.read() == 'QUIT':
                        break
                    if warning != previous_frame:
                        sys.stdout.write('\x1b[H\x1b[2J' + warning)
                        sys.stdout.flush()
                        previous_frame = warning
                    time.sleep(0.04)
                    continue
                if paused_at is not None:
                    if game.status == 'RUNNING':
                        duration = now - paused_at
                        game.started += duration
                        next_step += duration
                    paused_at = None
                    previous_frame = None
                    sys.stdout.write('\x1b[2J\x1b[H')
                if game.status == 'RUNNING':
                    if game.remaining(now) <= 0:
                        game.stop('TIME UP', now)
                    while game.status == 'RUNNING' and now >= next_step:
                        game.advance(next_step)
                        next_step += game.step_seconds
                if game.status == 'CLEAR' and recorded_run != game.run_id:
                    recorded_run = game.run_id
                    try:
                        store.record(game)
                        score_message = 'Score saved. P: high scores.'
                    except (sqlite3.Error, OSError) as exc:
                        score_message = f'Score could not be saved: {exc}'
                key = keyboard.read()
                if key == 'QUIT':
                    break
                if score_map is not None:
                    if key in MAPS:
                        score_map = key
                    elif key in ('SCORES', 'START'):
                        score_map = None
                elif key == 'SCORES' and game.status != 'RUNNING':
                    score_map = game.map_id
                elif key == 'RESET':
                    score_message = ''
                    game = Game(game.difficulty, game.map_id)
                elif key == 'MAP' and game.status != 'RUNNING':
                    score_message = ''
                    game = Game(game.difficulty, str(int(game.map_id) % len(MAPS) + 1))
                elif key in DIFFICULTY_KEYS:
                    game.set_difficulty(DIFFICULTY_KEYS[key])
                elif key == 'START' and game.status == 'READY':
                    game.start(now)
                    next_step = now + game.step_seconds
                elif key == 'FAST' and game.status == 'RUNNING':
                    old_interval = game.step_seconds
                    game.toggle_fast()
                    # Preserve fractional progress when changing speed.
                    next_step = now + max(0, next_step - now) * game.step_seconds / old_interval
                elif key in DIR:
                    game.slide(key)
                if score_map is not None:
                    if cached_score_map != score_map:
                        cached_score_frame = score_screen(store, score_map)
                        cached_score_map = score_map
                    frame = cached_score_frame
                else:
                    cached_score_map = None
                    frame = game.render(now, args.ascii)
                if score_map is None and score_message:
                    frame += '\n' + score_message
                if frame != previous_frame:
                    sys.stdout.write('\x1b[H' + frame.replace('\n', '\x1b[K\n') + '\x1b[K\x1b[J')
                    sys.stdout.flush()
                    previous_frame = frame
                time.sleep(0.04)
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
