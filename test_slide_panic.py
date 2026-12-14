"""Regression tests for the bundled maps and the local score database."""
import tempfile
import unittest
from collections import deque
from pathlib import Path

from slide_panic import (Game, ScoreStore, score_screen, MAPS, DIR,
                         DIFFICULTIES, FIXED_TILES, TIME_LIMIT, inside, normalize_key, terminal_warning)


# Known solutions, expressed as directions of the empty space.
SOLUTIONS = {'1': 'DRULD', '2': 'DDRRUUL', '3': 'DDLDDLL'}


def clear_game(map_id, difficulty, fast=False):
    game = Game(difficulty, map_id)
    game.start(0)
    for direction in SOLUTIONS[map_id]:
        if not game.slide(direction):
            raise AssertionError('Illegal solution move')
    if fast:
        game.toggle_fast()
    cross_directions = set()
    for step in range(1, 301):
        if game.board[game.y][game.x] == 'X':
            cross_directions.add(game.direction)
        game.advance(step * game.step_seconds)
        if game.status != 'RUNNING':
            break
    return game, cross_directions


class SlideTests(unittest.TestCase):
    def test_all_maps_all_difficulties(self):
        for map_id in MAPS:
            for difficulty in DIFFICULTIES:
                with self.subTest(map_id=map_id, difficulty=difficulty):
                    g, crossed = clear_game(map_id, difficulty)
                    self.assertEqual(g.status, 'CLEAR')
                    self.assertEqual(g.visited, g.checkpoints)
                    self.assertGreater(g.score, 0)
                    self.assertLess(g.finished, TIME_LIMIT)
                    if map_id == '3':
                        self.assertTrue(crossed & {'L', 'R'})
                        self.assertTrue(crossed & {'U', 'D'})

    def test_map_structure(self):
        for mid, m in MAPS.items():
            board = m['board']
            self.assertEqual(len(board), 5)
            self.assertTrue(all(len(row) == 5 for row in board))
            tiles = [t for row in board for t in row]
            self.assertEqual(tiles.count('.'), 1)
            self.assertEqual(tiles.count('G'), 1)
            self.assertEqual(tiles.count('C'), int(mid)-1)
            self.assertEqual(tiles.count('X'), 1)
            self.assertEqual(board[2][2], 'X')
            g = Game(map_id=mid)
            seen = {g.empty}
            queue = deque(seen)
            while queue:
                x, y = queue.popleft()
                for dx, dy in DIR.values():
                    nx, ny = x+dx, y+dy
                    if inside(nx, ny) and board[ny][nx] not in FIXED_TILES and (nx,ny) not in seen:
                        seen.add((nx,ny)); queue.append((nx,ny))
            self.assertEqual(len(seen), 25-tiles.count('C')-1)

    def test_carry_ball_and_fixed_tiles(self):
        g = Game(map_id='2'); g.start(0)
        self.assertTrue(g.slide('L'))
        self.assertEqual((g.x, g.y, g.px, g.py, g.direction), (1, 0, 0, 2, 'R'))
        self.assertEqual(g.empty, (0, 0))
        g = Game(map_id='3'); g.start(0)
        board = [row[:] for row in g.board]
        self.assertFalse(g.slide('L'))  # fixed CP
        self.assertEqual(g.board, board)
        self.assertEqual(g.moves, 0)
        g = Game(map_id='1'); g.start(0)
        self.assertTrue(g.slide('R'))
        self.assertFalse(g.slide('R'))  # fixed GOAL
        self.assertEqual(g.moves, 1)

    def test_cross_straight(self):
        for d, (dx,dy) in DIR.items():
            g = Game(); g.start(0)
            g.x = g.y = g.px = g.py = 2
            g.direction = d
            g.advance(1)
            self.assertEqual((g.px,g.py,g.direction), (2+dx,2+dy,d))

    def test_failure_and_time_limit(self):
        g = Game(); g.start(0)
        for step in range(1,20):
            g.advance(step)
        self.assertEqual(g.status, 'FALL')
        g = Game(map_id='2'); g.start(0)
        g.x, g.y, g.px, g.py = 4, 0, 1, 2
        g.advance(1)
        self.assertEqual(g.status, 'CP MISSED')
        g = Game(); g.start(0); g.advance(300)
        self.assertEqual(g.status, 'TIME UP')
        self.assertEqual(g.score, 0)

    def test_fast_and_score(self):
        a, _ = clear_game('3', 'VERY HARD')
        b, _ = clear_game('3', 'VERY HARD', fast=True)
        self.assertLess(b.finished, a.finished)
        self.assertGreater(b.score, a.score)
        self.assertEqual(b.score, int(300-b.finished)*5*10)

    def test_scores_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'scores.db'
            store = ScoreStore(path)
            self.assertFalse(store.record(Game()))
            self.assertFalse(path.exists())
            a,_ = clear_game('1','EASY')
            b,_ = clear_game('1','VERY HARD',fast=True)
            c,_ = clear_game('2','NORMAL')
            for g in (a,b,c):
                self.assertTrue(store.record(g))
                self.assertFalse(store.record(g))
            self.assertEqual(store.top('1')[0], (b.difficulty,b.finished,b.moves,b.score))
            self.assertEqual(len(store.top('1')),2)
            self.assertEqual(len(ScoreStore(path).top('2')),1)
            self.assertEqual(store.top('3'), [])
            self.assertIn('VERY HARD',score_screen(store,'1'))

    def test_fullwidth_keys(self):
        for key, expected in [('ｗ', 'U'), ('Ａ', 'L'), ('ｓ', 'D'),
                              ('Ｄ', 'R'), ('　', 'START'), ('Ｆ', 'FAST'),
                              ('ｑ', 'QUIT'), ('５', '5'), ('あ', None)]:
            self.assertEqual(normalize_key(key), expected)

    def test_terminal_warning(self):
        self.assertIsNone(terminal_warning(80, 40))
        self.assertIsNone(terminal_warning(120, 50))
        for cols, rows in [(79, 40), (80, 39), (20, 3)]:
            warning = terminal_warning(cols, rows)
            self.assertIsNotNone(warning)
            self.assertTrue(all(len(line) < cols for line in warning.splitlines()))
            self.assertLess(len(warning.splitlines()), rows)

    def test_render_ascii(self):
        for mid in MAPS:
            lines = Game(map_id=mid).render(0, ascii_only=True, color=False).splitlines()
            self.assertTrue(all(line.isascii() for line in lines))
            self.assertTrue(all(len(line)==50 for line in lines[5:30]))


if __name__ == '__main__':
    unittest.main()
