"""A picture in the real shape of the screen, such as 21:9, for Call of Duty games of the console generation.

The renderer of these games notes the shape of the TV once, when it starts: 4:3 or 16:9. The camera keeps its height
and works out from that shape how far it sees to the sides, and the menus and the screen elements keep their
proportions by it. So with the real shape in that place, a wide screen shows more of the world at the sides. The game
still draws into a picture of its own size, with narrower or wider pixels, and the runtime spreads it over the screen.
"""
from __future__ import annotations

# The function that notes the shape, by its own shape, and where: the start of its record, then three numbers. The first
# is the shape of the window. The other two are the shapes of a pixel in the scene and on the screen.
WINDOWS = {
    "5c6f1dafdad6e721d75f9d046ea90c8d1126580b": 32,        # World at War
    "d82ffe78c51d8ebf4fb769f33411ae15b780ef6c": 28,        # Modern Warfare 3
}


def place(lines: list[str]) -> int:
    """The address of the record: the first `lis` and the `addi` that belongs to it."""
    high = {}
    for line in lines:
        name, _, operands = line.strip().partition(" ")
        parts = operands.split(",")
        if name == "lis":
            high[parts[0]] = int(parts[1]) << 16
        elif name == "addi" and parts[1] in high and parts[0] == "r31":
            return (high[parts[1]] + int(parts[2])) & 0xFFFFFFFF
    return 0


SOURCE = """
#include <bit>
#include <rex/ppc/hook.h>

REX_EXTERN(__imp__sub_@FUNCTION@);
double LauncherPictureShape(double own);       // in launcher_menu.cpp

REX_HOOK_RAW(sub_@FUNCTION@) {
  __imp__sub_@FUNCTION@(ctx, base);
  constexpr u32 kShape = @RECORD@u + @SHAPE@u;
  const f32 own = std::bit_cast<f32>(REX_LOAD_U32(kShape));
  const f32 wanted = static_cast<f32>(LauncherPictureShape(own));
  if (own > 1.0f && own < 2.0f && wanted != own) {
    for (u32 i = 0; i < 3; ++i) {
      REX_STORE_U32(kShape + i * 4, std::bit_cast<u32>(std::bit_cast<f32>(REX_LOAD_U32(kShape + i * 4)) * (wanted / own)));
    }
  }
}
"""


def source(found: dict) -> str:
    text = SOURCE
    for key, value in found.items():
        text = text.replace(f"@{key.upper()}@", str(value))
    return text
