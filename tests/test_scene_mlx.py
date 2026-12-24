"""Offline tests of numbered scene generation. No model, MLX or GPU required."""

import json
import unittest
from tools.scene_mlx import PairSampler


class Tokens:
    eos_token_ids = {-1, -2}

    def encode(self, text, add_special_tokens):
        if add_special_tokens:
            raise AssertionError("Unexpected special tokens")
        return list(text)

    def decode(self, tokens):
        return "".join(tokens)


class SceneDecoding(unittest.TestCase):
    def test_model_ranked_quote_closes_strings_before_the_array(self):
        sampler = PairSampler(Tokens(), 2)
        output = sampler.prefix + sampler.choose("Жизнь")
        output += sampler.choose('.],[', lambda: iter(['.],[', 'другое слово', '."],', -1]))
        while sampler.pending:
            output += sampler.choose(None)
        output += sampler.choose("History")
        output += sampler.choose(']]', lambda: iter([']]', '"]]', -1]))
        while sampler.pending:
            output += sampler.choose(None)
        self.assertTrue(sampler.complete)
        self.assertEqual(json.loads(output), [[1, "Жизнь."], [2, "History"]])

    def test_does_not_close_literals_or_continue_after_eos(self):
        sampler = PairSampler(Tokens(), 2, literal_closings=[2])
        output = sampler.prefix
        for piece in ('[[b', 'ox]]', ' "', 'a]', '] end"'):
            output += sampler.choose(piece, lambda: self.fail('Unexpected alternative'))
            while sampler.pending:
                output += sampler.choose(None)
        self.assertEqual(json.loads(output), [[1, "[[box]] "], [2, "a]] end"]])
        for alternatives in [['word', -1, '"'], ['bad"]]'], [']']]:
            sampler = PairSampler(Tokens(), 1)
            self.assertIn(sampler.choose(']]', lambda: alternatives), Tokens.eos_token_ids)
            self.assertFalse(sampler.complete)

    def test_joins_bpe_tokens_without_changing_escaped_characters(self):
        sampler = PairSampler(Tokens(), 3)
        output = sampler.prefix
        for token in ['A ', '\\', '"quote\\" and \\\\', '!"],',
                      '日本語', '。"]', "Oʻzbekcha", '?"']:
            output += sampler.choose(token)
            while sampler.pending:
                self.assertFalse(sampler.complete)
                output += sampler.choose(None)
        self.assertEqual(json.loads(output), [[1, 'A "quote" and \\!'],
                                              [2, '日本語。'], [3, "Oʻzbekcha?"]])
        self.assertTrue(sampler.complete)
        self.assertIn(sampler.choose(None), Tokens.eos_token_ids)

    def test_indices_above_nine_and_multiline_text(self):
        sampler = PairSampler(Tokens(), 32)
        output = sampler.prefix
        for _ in range(32):
            output += sampler.choose('Hello\\nWorld')
            output += sampler.choose('"')
            while sampler.pending:
                output += sampler.choose(None)
        self.assertEqual(json.loads(output), [[i, "Hello\nWorld"] for i in range(1, 33)])
        self.assertTrue(sampler.complete)
        for invalid in (False, 0, -1, 33):
            with self.assertRaises(ValueError):
                PairSampler(Tokens(), invalid)

    def test_early_end_and_compound_tokens_cannot_supply_missing_text(self):
        for token in [-1, -2, 'bad"extra', '\ufffd"]', 'good"],[8,"bad']:
            sampler = PairSampler(Tokens(), 2)
            self.assertIn(sampler.choose(token), Tokens.eos_token_ids)
            self.assertFalse(sampler.complete)
        sampler = PairSampler(Tokens(), 1)
        sampler.choose('End!"')
        self.assertFalse(sampler.complete)
        broken = Tokens()
        broken.decode = lambda tokens: "different"
        with self.assertRaises(ValueError):
            PairSampler(broken, 2).fixed(PairSampler.prefix)
