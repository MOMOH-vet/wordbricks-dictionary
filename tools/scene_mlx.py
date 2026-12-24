"""Optional private author worker. Needs local MLX weights on Apple silicon."""
import json
import os
from pathlib import Path
import sys


class PairSampler:
    """Only sample the text inside each numbered string. Emit separators and
    indices as part of the decoding grammar, never by editing a model answer.
    The normal JSON, line and placeholder checks still apply to the entire reply.
    """

    prefix = '[[1,"'

    def __init__(self, tokenizer, count, *, literal_closings=()):
        if type(count) is not int or not 1 <= count <= 32:
            raise ValueError("Invalid line count")
        self.tokenizer = tokenizer
        self.count = count
        self.current = 1
        self.pending = []
        self.escaped = False
        self.brackets = 0
        self.literal_closings = frozenset(literal_closings)
        self.stop = next(iter(tokenizer.eos_token_ids))
        self.failed = False

    def fixed(self, characters):
        tokens = self.tokenizer.encode(characters, add_special_tokens=False)
        if not tokens or self.tokenizer.decode(tokens) != characters:
            raise ValueError("Incompatible decoder")
        return tokens

    def choose(self, token, alternatives=None):
        if self.pending:
            return self.pending.pop()
        if self.current > self.count or self.failed or token in self.tokenizer.eos_token_ids:
            return self.stop
        piece = self.tokenizer.decode([token])
        escaped, brackets = self.escaped, self.brackets
        for i, c in enumerate(piece):
            if escaped:
                escaped = False
            elif c == '\\':
                escaped = True
            elif c == '[':
                brackets += 1
            elif c == ']':
                if brackets:
                    brackets -= 1
                elif self.current not in self.literal_closings:
                    # A common competing BPE token is ]] instead of "]].
                    # Constrain the next token before it enters the sequence.
                    # Only a model-ranked closing quote with the same visible
                    # prefix can replace it. Keep bracketed text and source
                    # literals intact. Never append a quote after early EOS.
                    if alternatives and all(ch in '[], \n\r\t' for ch in piece[i:]):
                        prefix = piece[:i] + '"'
                        for candidate in alternatives():
                            if candidate in self.tokenizer.eos_token_ids:
                                break
                            alt = self.tokenizer.decode([candidate])
                            if alt.startswith(prefix) and all(ch in '[], \n\r\t' for ch in alt[len(prefix):]):
                                return self.choose(candidate)
                    self.failed = True
                    return self.stop
            elif c == '"':
                # BPE can join punctuation at the end of a line to its
                # closing quote. Preserve every byte of the translated text.
                if '\ufffd' in piece or any(ch not in ' \t\n\r[],"' for ch in piece[i+1:]):
                    self.failed = True
                    return self.stop
                self.current += 1
                self.escaped, self.brackets = False, 0
                suffix = ']]' if self.current > self.count else '],[' + str(self.current) + ',"'
                self.pending = self.fixed(piece[:i+1] + suffix)[::-1]
                return self.pending.pop()
        self.escaped, self.brackets = escaped, brackets
        return token

    def __call__(self, probabilities):
        import mlx.core as mx
        def alternatives():
            return reversed(mx.argsort(probabilities, axis=-1)[..., -16:].reshape(-1).tolist())

        guess = None if self.pending or self.current > self.count else mx.argmax(probabilities, axis=-1).item()
        return mx.array([self.choose(guess, alternatives)], dtype=mx.uint32)

    @property
    def complete(self):
        return self.current > self.count and not self.pending and not self.failed


def run(folder):
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                      HF_HUB_DISABLE_TELEMETRY="1", TOKENIZERS_PARALLELISM="false")
    path = Path(folder).resolve(strict=True)
    if not path.is_dir() or not (path / "config.json").is_file() or not any(path.glob("*.safetensors")):
        raise ValueError("Expected a local safetensors model directory")
    from mlx_lm import load, stream_generate
    model, tokenizer = load(str(path), trust_remote_code=False,
                            tokenizer_config={"local_files_only": True, "trust_remote_code": False})
    while raw := sys.stdin.buffer.readline(160001):
        if len(raw) > 160000 or not raw.endswith(b"\n"):
            raise ValueError("Oversized request")
        messages = json.loads(raw)
        if ([m["role"] for m in messages] != ["system", "user"]
                or any(not isinstance(m["content"], str) for m in messages)):
            raise ValueError("Invalid messages")
        tokens = tokenizer.apply_chat_template(messages, tokenize=True, add_generation_prompt=True,
                                               enable_thinking=False)
        lines = json.loads(messages[1]["content"])["lines"]
        budget = min(4096, 96 + sum(24 + 3 * len(row["text"]) for row in lines))
        sampler = PairSampler(tokenizer, len(lines), literal_closings=(
            i for i, row in enumerate(lines, 1) if ']' in row['text']))
        tokens = list(tokens) + sampler.fixed(sampler.prefix)
        if not 0 < len(tokens) <= 8192 or any(row["number"] != i for i, row in enumerate(lines, 1)):
            raise ValueError("Invalid context or line order")
        text, reason = sampler.prefix, None
        for step in stream_generate(model, tokenizer, prompt=tokens, max_tokens=budget, sampler=sampler):
            text += step.text
            if len(text) > len(lines) * 2400 + 128:
                reason = "size"
                break
            if len(text) >= 64 and any(text.endswith(text[-n:] * 6) for n in range(2, 49)):
                reason = "repetition"
                break
        if step.finish_reason == "length":
            reason = "length"
        if not reason and not sampler.complete:
            reason = "incomplete"
        response = {"text": text if not reason else "", "reason": reason, "inputTokens": len(tokens),
                    "outputTokens": step.generation_tokens, "peakGB": step.peak_memory}
        print(json.dumps(response, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    try:
        run(sys.argv[1])
    except Exception as error:
        # Model exceptions and tokenizer errors may include private source text.
        print(f"Local MLX translation failed ({type(error).__name__}).", file=sys.stderr)
        sys.exit(1)
