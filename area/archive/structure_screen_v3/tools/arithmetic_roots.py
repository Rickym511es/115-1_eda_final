"""Arithmetic templates for complete, LSB-first multi-output truth tables."""
from pathlib import Path


def signed(word, width):
    return word - (1 << width) if word & (1 << (width - 1)) else word


def matching_models(outputs):
    """The rightmost character is assignment zero. Output row zero is the LSB."""
    size = len(outputs[0])
    width = size.bit_length() - 1
    out_bits = len(outputs)
    if out_bits == 2 * width:
        models = ["unsigned_square", "signed_square"]
    elif out_bits == width and width % 2 == 0:
        models = ["unsigned_product", "signed_product"]
    else:
        return []

    def evaluate(index, model):
        if model.endswith("_square"):
            a = b = index
            bits = width
        else:
            bits = width // 2
            a, b = index >> bits, index & ((1 << bits) - 1)
        if model.startswith("signed_"):
            a, b = signed(a, bits), signed(b, bits)
        return (a * b) & ((1 << out_bits) - 1)

    def agrees(index, model):
        value = evaluate(index, model)
        return all((row[-1 - index] == ord("1")) == bool(value & (1 << j))
                   for j, row in enumerate(outputs))

    probes = (0, 1, size - 1, size // 2 - 1, size // 3)
    return [model for model in models if all(agrees(i, model) for i in probes)
            and all(agrees(i, model) for i in range(size))]


class AdderTree:
    """Structurally hashed AND/inverter graph used to emit a BLIF for ABC."""

    def __init__(self, width):
        self.inputs = [2 * i for i in range(1, width + 1)]
        self.depth = [0] * (width + 1)
        self.gates = {}

    def both(self, a, b):
        if a == 0 or b == 0 or a == (b ^ 1):
            return 0
        if a == b or b == 1:
            return a
        if a == 1:
            return b
        key = tuple(sorted((a, b)))
        if key not in self.gates:
            self.gates[key] = 2 * len(self.depth)
            self.depth.append(1 + max(self.depth[a >> 1], self.depth[b >> 1]))
        return self.gates[key]

    def either(self, a, b):
        return self.both(a ^ 1, b ^ 1) ^ 1

    def xor(self, a, b):
        return self.both(self.either(a, b), self.both(a, b) ^ 1)

    def compress(self, columns):
        heights = [2]
        while heights[-1] < max(map(len, columns)):
            heights.append(3 * heights[-1] // 2)
        for target in reversed(heights[:-1]):
            for i, col in enumerate(columns):
                while len(col) > target:
                    col.sort(key=lambda x: self.depth[x >> 1])
                    full = len(col) > target + 1
                    a, b = col.pop(0), col.pop(0)
                    partial, carry = self.xor(a, b), self.both(a, b)
                    if full:
                        c = col.pop(0)
                        carry = self.either(carry, self.both(partial, c))
                        partial = self.xor(partial, c)
                    col.append(partial)
                    if i + 1 < len(columns):
                        columns[i + 1].append(carry)
        outputs = []
        carry = 0
        for col in columns:
            a, b = (col + [0, 0])[:2]
            partial = self.xor(a, b)
            outputs.append(self.xor(partial, carry))
            carry = self.either(self.both(a, b), self.both(partial, carry))
        return outputs

    def product(self, model):
        square = model.endswith("_square")
        bits = len(self.inputs) if square else len(self.inputs) // 2
        cols = [[] for _ in range(2 * bits)]
        correction = 0
        for i, a in enumerate(self.inputs[:bits]):
            if square:
                cols[2 * i].append(a)
            rhs = self.inputs[:i] if square else self.inputs[bits:]
            for j, b in enumerate(rhs):
                column = i + j + int(square)
                term = self.both(a, b)
                if model.startswith("signed_") and ((i == bits - 1) != (j == bits - 1)):
                    # -p * 2^k = (~p) * 2^k - 2^k for a one-bit partial product.
                    term ^= 1
                    correction -= 1 << column
                cols[column].append(term)
        for i, col in enumerate(cols):
            if (correction >> i) & 1:
                col.append(1)
        return self.compress(cols)

    def write_blif(self, path: Path, outputs):
        with path.open("w", encoding="ascii") as f:
            f.write(".model arithmetic\n.inputs " + " ".join(f"n{x >> 1}" for x in self.inputs))
            f.write("\n.outputs " + " ".join(f"y{i}" for i in range(len(outputs))))
            f.write("\n.names n0\n")
            for (a, b), result in self.gates.items():
                f.write(f".names n{a >> 1} n{b >> 1} n{result >> 1}\n")
                f.write(f"{1 - (a & 1)}{1 - (b & 1)} 1\n")
            for i, lit in enumerate(outputs):
                f.write(f".names n{lit >> 1} y{i}\n{1 - (lit & 1)} 1\n")
            f.write(".end\n")
