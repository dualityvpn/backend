"""
A partner's payout wallet is an address for USDC on Polygon (PoS): an EVM address, ``0x`` and 20 bytes in hex. A
mixed-case address carries the EIP-55 checksum, which is checked; an all-lowercase (or all-uppercase) one has none.
"""
import re

EVM_ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}")
ZERO_ADDRESS = "0x" + "0" * 40
# A Polygon transaction id: 0x and the Keccak-256 of the transaction, 64 hex digits.
EVM_TRANSACTION_HASH = re.compile(r"0x[0-9a-fA-F]{64}")

# Keccak-256 as Ethereum uses it (the original Keccak padding, not NIST SHA3-256): rate 136 bytes, 24 rounds of
# Keccak-f[1600] over 25 lanes of 64 bits.
KECCAK_RATE = 136
KECCAK_ROUND_CONSTANTS = (
    0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000,
    0x000000000000808B, 0x0000000080000001, 0x8000000080008081, 0x8000000000008009,
    0x000000000000008A, 0x0000000000000088, 0x0000000080008009, 0x000000008000000A,
    0x000000008000808B, 0x800000000000008B, 0x8000000000008089, 0x8000000000008003,
    0x8000000000008002, 0x8000000000000080, 0x000000000000800A, 0x800000008000000A,
    0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008,
)
# The rotation of lane (x, y), indexed [x][y].
KECCAK_ROTATIONS = (
    (0, 36, 3, 41, 18),
    (1, 44, 10, 45, 2),
    (62, 6, 43, 15, 61),
    (28, 55, 25, 21, 56),
    (27, 20, 39, 8, 14),
)
LANE_MASK = (1 << 64) - 1


def rotate_left(lane: int, bits: int) -> int:
    return ((lane << bits) | (lane >> (64 - bits))) & LANE_MASK if bits else lane


def keccak_f(state: list[list[int]]) -> list[list[int]]:
    """The Keccak-f[1600] permutation of ``state``, lanes indexed [x][y]."""
    for round_constant in KECCAK_ROUND_CONSTANTS:
        parity = [state[x][0] ^ state[x][1] ^ state[x][2] ^ state[x][3] ^ state[x][4] for x in range(5)]
        theta = [parity[(x - 1) % 5] ^ rotate_left(parity[(x + 1) % 5], 1) for x in range(5)]
        state = [[state[x][y] ^ theta[x] for y in range(5)] for x in range(5)]
        moved = [[0] * 5 for _ in range(5)]
        for x in range(5):
            for y in range(5):
                moved[y][(2 * x + 3 * y) % 5] = rotate_left(state[x][y], KECCAK_ROTATIONS[x][y])
        state = [[moved[x][y] ^ (~moved[(x + 1) % 5][y] & moved[(x + 2) % 5][y]) for y in range(5)]
                 for x in range(5)]
        state[0][0] ^= round_constant
    return state


def keccak_256(data: bytes) -> bytes:
    """The Keccak-256 digest of ``data``, as Ethereum computes it."""
    padded = bytearray(data) + b"\x01" + b"\x00" * (-(len(data) + 1) % KECCAK_RATE)
    padded[-1] |= 0x80
    state = [[0] * 5 for _ in range(5)]
    for offset in range(0, len(padded), KECCAK_RATE):
        block = padded[offset:offset + KECCAK_RATE]
        for lane in range(KECCAK_RATE // 8):
            state[lane % 5][lane // 5] ^= int.from_bytes(block[lane * 8:lane * 8 + 8], "little")
        state = keccak_f(state)
    return b"".join(state[lane % 5][lane // 5].to_bytes(8, "little") for lane in range(4))


def eip55_checksummed(address: str) -> str:
    """``address`` (0x and 40 hex digits) with the EIP-55 checksum case: a letter is upper case when the matching
    hex digit of the Keccak-256 of the lowercase address is 8 or more."""
    digits = address[2:].lower()
    digest = keccak_256(digits.encode("ascii")).hex()
    return "0x" + "".join(digit.upper() if int(digest[index], 16) >= 8 else digit
                          for index, digit in enumerate(digits))


def is_evm_address(text: str) -> bool:
    """
    ``text`` is an address USDC on Polygon (PoS) can be sent to: 0x and 40 hex digits, not the zero address, and,
    when it mixes cases, with a valid EIP-55 checksum.
    """
    if EVM_ADDRESS.fullmatch(text) is None or text.lower() == ZERO_ADDRESS:
        return False
    digits = text[2:]
    if digits == digits.lower() or digits == digits.upper():
        return True
    return text == eip55_checksummed(text)


def is_evm_transaction_hash(text: str) -> bool:
    """``text`` is a Polygon transaction id: 0x and 64 hex digits."""
    return EVM_TRANSACTION_HASH.fullmatch(text) is not None
