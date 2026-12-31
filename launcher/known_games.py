"""Fixes for particular games, applied only to the exact executable they were checked against.

A game is recognized by the section digest in its XEX header, or by its title ID, media ID and version
together, so another region or a different game never gets addresses that do not belong to it.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import syndicate


@dataclass(frozen=True)
class Patch:
    """A switch that changes single instructions of the game while it runs."""
    id: str
    label: str
    help: str
    default: bool
    sites: tuple[tuple[int, str, int], ...]     # address, register, the value it gets. No register: skip it.


@dataclass(frozen=True)
class Part:
    """Code that replaces one function, which is found again by its shape after an update moved it."""
    address: str          # where it is in the build this was written for
    shape: str            # engine.fingerprint of the function
    source: str


@dataclass(frozen=True)
class CodEngine:
    """Where one exact build of a Call of Duty game keeps the things that cheats change.

    Read from the recompiled code of each game: `value` and `type` from the functions that use its variables, the
    player from the function that hurts him, which leaves when bit 0 of `flags` is set. World at War still has the
    console commands for these things, and they show the rest. The structure names follow github.com/Lierrmm/codxe (MIT).
    """
    value: int            # in a variable of the engine
    type: int
    entity: int           # the first player
    client: int           # in an entity
    flags: int
    noclip: int = 0       # in a client
    points: int = 0
    commands: bool = False        # understands "give"
    health: int = 0       # in an entity
    weapon_time: int = 0  # in a client: milliseconds until the weapon is ready again
    grenade: int = 0      # milliseconds left on the grenade in the hand
    events: dict = field(default_factory=dict)                   # what the weapon does -> the engine's number for it
    levels: tuple[tuple[str, str], ...] = ()                     # name, what the engine calls it


WAW_COD = CodEngine(
    value=12, type=10, entity=0x82918F00, client=384, flags=436, noclip=8760, points=8376, commands=True, health=456,
    weapon_time=64, grenade=72,
    events={"dry": 13, "reload": 17, "reload_empty": 18, "shell": 22, "shot": 28, "last_shot": 29, "bolt": 30},
    levels=(("Nacht der Untoten (Zombies)", "nazi_zombie_prototype"), ("Verrückt (Zombies, needs its DLC)", "nazi_zombie_asylum"),
            ("Shi No Numa (Zombies, needs its DLC)", "nazi_zombie_sumpf"), ("Der Riese (Zombies, needs its DLC)", "nazi_zombie_factory"),
            ("Semper Fi", "mak"), ("Little Resistance", "pel1"), ("Hard Landing", "pel2"), ("Vendetta", "sniper"),
            ("Their Land, Their Blood", "see1"), ("Burn 'em Out", "pel1a"), ("Relentless", "pel1b"), ("Blood and Iron", "see2"),
            ("Ring of Steel", "ber1"), ("Eviction", "ber2"), ("Black Cats", "pby_fly"), ("Blowtorch and Corkscrew", "oki2"),
            ("Breaking Point", "oki3"), ("Heart of the Reich", "ber3"), ("Downfall", "ber3b")))
MW3_COD = CodEngine(
    value=8, type=6, entity=0x82F4E160, client=268, flags=316, health=336, weapon_time=512, grenade=52,
    events={"dry": 18, "reload": 24, "reload_empty": 25, "shell": 29})


@dataclass(frozen=True)
class KnownGame:
    name: str
    version: int                      # raise when the fixes change, so games are recompiled once
    manifest: tuple[str, ...] = ()    # extra keys for the main executable
    functions: tuple[str, ...] = ()   # starts of functions the analysis misses
    patches: tuple[Patch, ...] = ()
    source: str = ""                  # C++ that replaces game functions of this exact build
    parts: tuple[Part, ...] = ()      # C++ for functions that can move
    settings: dict = field(default_factory=dict)
    note: str = ""
    quiet: tuple[str, ...] = ()       # parts of the runtime that write an error in every frame, which costs speed
    cod: CodEngine | None = None
    own: object = None                # a module with this game's own features, such as syndicate.py. Only for this exact build


# Modern Warfare 3, USA/Europe disc, default.xex 0.0.0.2 (campaign and Special Ops).
#
# Memory: the game commits almost all of the console's memory at startup. SDK 0.16 also counts kernel
#   objects against its 480 MB cap, a thread then fails to start, and the game quits by itself.
# setjmp/longjmp: the script engine uses them to recover from script errors.
# 821CF6C8: looks up the handler of an AI state and jumps to it. The analysis reads the jump as a switch
#   with empty targets and turns it into a crash.
MW3_SOURCE = """
#include <rex/ppc/hook.h>

REX_HOOK_RAW(sub_821CF6C8) {
  constexpr u32 kStateTables = 0x82502190;  // one table of states for each kind of actor
  constexpr u32 kStateSize = 28;            // the first word of a state is its handler

  const u32 actor = ctx.r3.u32;
  const u32 depth = REX_LOAD_U32(actor + 64);
  const u32 kind = REX_LOAD_U32(actor + 8);
  const u32 state = REX_LOAD_U32(actor + 16 + depth * 4);
  const u32 table = REX_LOAD_U32(kStateTables + kind * 4);
  const u32 handler = REX_LOAD_U32(table + state * kStateSize);
  ctx.ctr.u64 = handler;
  REX_MUSTTAIL return rex::ppc::ResolveFunction(handler)(ctx, base);
}
"""

# World at War, USA/Europe disc, default.xex 0.0.0.8 (campaign and Nazi Zombies).
#
# Its audio library keeps a set of mixing buffers for each processor that has an audio thread, and picks
# one by the processor number in the thread's block (r13 + 268). The console calls the last mixing stage,
# 82396FB0, on processor 4. The runtime's thread reports 0, which has no buffers, so the game's reverb
# reads from a null pointer. The cause is described in docs/audio.md of github.com/yassinsolim/mw3-recomp.
WAW_SOURCE = """
#include <rex/ppc/hook.h>

REX_EXTERN(__imp__sub_82396FB0);

REX_HOOK_RAW(sub_82396FB0) {
  constexpr u32 kProcessorNumber = 268;
  constexpr u8 kAudioProcessor = 4;
  REX_STORE_U8(ctx.r13.u32 + kProcessorNumber, kAudioProcessor);
  __imp__sub_82396FB0(ctx, base);
}
"""

# Nazi Zombies without the campaign. 82238978 adds a line of text (r4) to the game's own command queue.
# The menus offer Zombies once the profile's mission counter, mis_01, reaches 15, and their entry then runs
# "devmap nazi_zombie_prototype". Both commands are sent from here instead. The last command of the game's
# startup, "splitscreencontrols", shows that the menus are ready.
WAW_ZOMBIES_SOURCE = """
#include <atomic>
#include <chrono>
#include <cstdlib>
#include <cstring>
#include <string_view>

REX_EXTERN(__imp__sub_82238978);

namespace {

using Clock = std::chrono::steady_clock;

bool SwitchedOn(const char* name) {
  const char* value = std::getenv(name);
  return value && std::strcmp(value, "1") == 0;
}

// Sends one command. The text goes into unused guest stack, far enough below the caller to be safe.
void SendCommand(PPCContext& ctx, u8* base, std::string_view text) {
  const u32 stack = ctx.r1.u32;
  const u32 place = (stack - 0x800) & ~u32{15};
  for (u32 i = 0; i < text.size(); ++i) {
    REX_STORE_U8(place + i, static_cast<u8>(text[i]));
  }
  REX_STORE_U8(place + static_cast<u32>(text.size()), 0);
  const PPCContext saved = ctx;
  ctx.r1.u64 = (stack - 0xA00) & ~u32{15};
  ctx.r3.u64 = 0;
  ctx.r4.u64 = place;
  __imp__sub_82238978(ctx, base);
  ctx = saved;
}

bool StartsWith(u8* base, u32 address, std::string_view text) {
  for (u32 i = 0; i < text.size(); ++i) {
    if (REX_LOAD_U8(address + i) != static_cast<u8>(text[i])) {
      return false;
    }
  }
  return true;
}

}  // namespace

REX_HOOK_RAW(sub_82238978) {
  static const bool unlock = SwitchedOn("RECOMP_PATCH_UNLOCK_ZOMBIES");
  static const bool start = SwitchedOn("RECOMP_PATCH_START_ZOMBIES");
  static const Clock::time_point first = Clock::now();
  static std::atomic<bool> menus_ready{false};
  static std::atomic<bool> started{false};
  static std::atomic<i64> last_unlock{-10};

  const u32 text = ctx.r4.u32;
  const i64 seconds = std::chrono::duration_cast<std::chrono::seconds>(Clock::now() - first).count();
  const bool last_startup_command = text && StartsWith(base, text, "splitscreencontrols");
  __imp__sub_82238978(ctx, base);

  // A mod can change the startup commands, so the clock is the second sign that the menus are up.
  if (last_startup_command || seconds >= 40) {
    menus_ready = true;
  }
  if (!menus_ready) {
    return;
  }
  // Signing in loads the profile again, so this is repeated while the menus send commands.
  if (unlock && !started && seconds - last_unlock >= 2) {
    last_unlock = seconds;
    SendCommand(ctx, base, "set mis_01 20\\n");
  }
  if (start && !started.exchange(true)) {
    SendCommand(ctx, base, "devmap nazi_zombie_prototype\\n");
  }
}
"""

WAW_PATCHES = (
    Patch("unlock_zombies", "Unlock Nazi Zombies", "No need to finish the campaign. In the game, choose Solo, "
          "Mission Select, and go to the end of the list. This also opens every mission in your profile.", True, ()),
    Patch("start_zombies", "Start straight in Nazi Zombies", "Skips the menus and loads Nacht der Untoten. "
          "Turn this off to play the campaign.", False, ()),
)

WAW_PARTS = (
    Part("82396FB0", "cdc9911ff0b072731886974d8e736070b2452a6a", WAW_SOURCE),
    Part("82238978", "445d43d65ccc083053acc2aa288a3716e94135aa", WAW_ZOMBIES_SOURCE),
)
WAW_NOTE = "Campaign and Nazi Zombies. Multiplayer is a separate program on the disc."

# Gears of War 3, disc version 0.0.0.11, media ID 58122AD6.
#
# The function starts come from gears-of-war-3-recomp by Flippage and contributors (BSD-3-Clause,
# https://github.com/Flippage/gears-of-war-3-recomp). The patch sites come from the community patches in
# xenia-canary/game-patches, as located by that project.
GEARS3_FUNCTIONS = tuple("""
    822A3D68 822BE928 822CDF50 822DC840 823560C0 823565B0 823824A0 823824B0 823824C0 823824D0
    823824E0 8238C058 8238C4A0 8239D7A0 823B4428 823B4438 823D4F78 82444780 82444790 8244C360
    82458520 82466E48 824AD4A8 824B8CF0 824B8D00 824BAA48 8265B260 8271C710 82896C58 828C6C60
    829025F8 829552C8 82995328 82995348 829953D8 829953F0 8299D138 829AD8B8 829DD1C0 82A3A100
    82A55758 82B14930 82B1BAA0 82B1BAB0 82B1BAB8 82B1BAC0 82B1BB18 82B21EF0 82B21EF8 82B21F08
    82B21F10 82B21F18 82B21F20 82B21F28 82B21F30 82B222A0 82B222B0 82B222B8 82B222C0 82B222C8
    82B222D0 82B222D8 82B229E0 82B22EC8 82B25748 82B259D8 82B26D60 82B27A08 82B45770 82B6D1E8
    82B6D200 82B82BA8 82B82BC8 82B82C10 82B82C30 82B8C670 82B8C680 82BA6268 82BA6280 82BA6298
    82BA62B0 82BA62C8 82BA62E0 82BA62F8 82BA6310 82BC6870 82BC9D98 82BFC6A0 82C0AD80 82C0AE40
    82C0AE58 82C27230 82C2AF68 82C2AFA0 82C2B000 82C38260 82C690A0 82C797E8 82C79B60 82D055B0
    82D05710 82D057A8 82D37178 82D37198 82D680C0 82D680F0 82D6BBB8 82D6BC18 82D6BC48 82D6BC98
    82D6BCA0 82D6BCA8 82D6BCB0 82D6BCC0 82D6BCD0 82D6BCE0 82D6BCF0 82D6BD00 82D6BD10 82D6BD20
    82D6BD30 82D6BD70 82D6BD78 82D6BD80 82D6BD88 82D6BDB0 82D6BE00 82D6BE18 82D6BE50 82D6BE80
    82D6BE98 82D6BEB0 82D6BEE8 82D6BF00 82D6BFB0 82DAB1B0 82DB0860 82DB80F0 82DCE010 82DD28D8
    82DF5C28 82DF9828 82DFB0C8 82DFC5B8 82DFD2B8 82DFE1C8 82DFF310 82E01430 82E021F8 82E04D10
    82E10418 82E10A60 82E305D0 82E305D8 82E305E0 82E306B0 82E30A50 82E30A68 82E30A80 82E30A98
    82E30AB0 82E32E48 82E503A8 82E59CE8 82E5BB58 82E7B5F0 82E7D858 82E7D8B8 82E80F18 82E85440
    82E85460 82E855A8 82E855D8 82E85608 82EAE778 82ED6230 82EDD390 82EDD398 82EDD3A0 82FDCE58
    82FDD3E4 82FDD564 82FDD6E4 82FDD864 82FDD9E4 82FDDBB0 82FDDD7C
""".split())

GEARS3_PATCHES = (
    Patch("unlock_fps", "Unlock 30 fps", "Removes the game's 30 fps cap, for 60 fps at the original refresh rate. "
          "Raise Game refresh rate under Frame rate to go higher.", True,
          ((0x8253D9B0, "", 0), (0x82AF66BC, "r11", 1))),
    Patch("no_motion_blur", "Turn off motion blur", "Also avoids ghosting when the camera turns quickly.", True,
          ((0x82430640, "r11", 0), (0x827A2BCC, "r11", 0))),
    Patch("no_dof", "Turn off depth of field", "", False, ((0x824BAA50, "r11", 0), (0x82593DC4, "r11", 0))),
    Patch("no_bloom", "Turn off bloom", "", False, ((0x82593DC0, "r10", 0),)),
    Patch("no_ao", "Turn off ambient occlusion", "Faster, with flatter shading in corners.", False,
          ((0x82762C54, "r11", 0), (0x827C9628, "r11", 0))),
    Patch("no_flares", "Turn off lens flares", "", False, ((0x82861FD0, "r10", 0),)),
)

# (title ID, media ID, version) for games whose digest is not known here.
BY_VERSION: dict[tuple[str, str, str], KnownGame] = {
    ("4D5308AB", "58122AD6", "0.0.0.11"): KnownGame(
        name="Gears of War 3",
        version=1,
        functions=GEARS3_FUNCTIONS,
        patches=GEARS3_PATCHES,
        settings={"memexport": False},
        note="Start with Original render resolution. This game's colors break at higher ones.",
    ),
}

KNOWN: dict[str, KnownGame] = {
    "74923d01a59be188e58d61f5a8694ebe4f685803": KnownGame(
        name="Call of Duty: Modern Warfare 3",
        version=5,
        manifest=("setjmp_address = 0x824C0AF0", "longjmp_address = 0x824C1590"),
        source=MW3_SOURCE,
        settings={"memory": 0},
        note="Campaign and Special Ops only. Multiplayer is a separate program on the disc.",
        cod=MW3_COD,
    ),
    "4344dd3ba37eab7a4f2156c036f7d3a57b460505": KnownGame(
        name="Call of Duty: World at War",
        version=8,
        parts=WAW_PARTS,
        patches=WAW_PATCHES,
        settings={"memory": 0},
        note=WAW_NOTE,
        cod=WAW_COD,
    ),
    "866bf5405948b11b2e58306f35acb3d67b155e7a": KnownGame(
        name="Syndicate",
        version=1,
        settings={"memory": 0},
        quiet=("gpu",),               # the game often clears an empty part of the picture
        note="Campaign. The online co-op needed EA's servers, which are gone.",
        own=syndicate,
    ),
}
NONE = KnownGame("", 0)


# Other editions, and the games above once a title update has changed their code. Call of Duty games on this
# engine take nearly all of the console's memory at startup, as MW3 does. `cod` is that of the disc here, and
# engine.locate corrects it from the code of the build at hand.
BY_TITLE: dict[str, KnownGame] = {
    "4156081C": KnownGame(name="Call of Duty: World at War", version=6, parts=WAW_PARTS, patches=WAW_PATCHES,
                          settings={"memory": 0}, note=WAW_NOTE, cod=WAW_COD),
    "415608CB": KnownGame(name="Call of Duty: Modern Warfare 3", version=4, settings={"memory": 0},
                          note="Campaign and Special Ops only. Multiplayer is a separate program on the disc.", cod=MW3_COD),
}


def lookup(source) -> KnownGame:
    return (KNOWN.get(source.digest) or BY_VERSION.get((source.title_id, source.media_id, source.version))
            or BY_TITLE.get(source.title_id, NONE))


def patch_manifest(game: KnownGame) -> str:
    """The TOML that puts the patches of a game into its recompiled code."""
    out = ["# Written by the launcher for this exact game.", "[functions]"]
    out += [f"0x{address} = {{}}" for address in game.functions]
    for address, name, registers in game.own.HOOKS if game.own else ():
        names = ", ".join(f'"{register}"' for register in registers)
        out += ["", "[[midasm_hook]]", f"address = 0x{address:08X}", f'name = "{name}"', f"registers = [{names}]"]
    for patch in game.patches:
        for number, (address, register, _) in enumerate(patch.sites):
            registers = f'"{register}"' if register else ""
            out += ["", "[[midasm_hook]]", f"address = 0x{address:08X}", f'name = "launcher_{patch.id}_{number}"',
                    f"registers = [{registers}]", f"jump_address_on_true = 0x{address + 4:08X}"]
    return "\n".join(out) + "\n"


def patch_source(patches: tuple[Patch, ...], number: dict[str, int]) -> str:
    """The hooks of the launcher's own patches. `number` is the place of each one in the list of switches."""
    out = []
    for patch in patches:
        for site, (_, register, value) in enumerate(patch.sites):
            parameter = f"PPCRegister& {register}" if register else ""
            change = f" {register}.s64 = {value};" if register else ""
            out.append(f"bool launcher_{patch.id}_{site}({parameter}) "
                       f"{{ if (!LauncherSwitch({number[patch.id]})) return false;{change} return true; }}")
    return "\n".join(out) + "\n" if out else ""
