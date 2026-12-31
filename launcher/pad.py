"""The special parts of a PS5 controller: its speaker, the triggers that push back, and the light bar.

The game reports what the player's weapon does through one function, as numbers. `source` listens there. `CODE` turns
that into sounds, trigger resistance and light. The sounds are made by the launcher itself, so no game sound is copied.
The speaker is a USB sound device with four channels, so it needs the cable. The triggers and the light also work without.
The layout of the controller's report is public in the Linux driver hid-playstation and in SDL.
"""
from __future__ import annotations

ROLES = ("dry", "reload", "reload_empty", "shell", "shot", "last_shot", "bolt")


def source(cod, events: str) -> str:
    """Listens to the weapon of the first player. The game also predicts events for the picture, which are left out."""
    numbers = "\n".join(f"    case {cod.events[role]}: LauncherPadEvent({place}, time); break;"
                        for place, role in enumerate(ROLES) if role in cod.events)
    text = SOURCE
    for mark, value in (("EVENTS", events), ("ENTITY", cod.entity), ("CLIENT", cod.client), ("HEALTH", cod.health),
                        ("TIME", cod.weapon_time), ("GRENADE", cod.grenade), ("CASES", numbers)):
        text = text.replace(f"@{mark}@", str(value))
    return text


SOURCE = """
#include <rex/ppc/hook.h>

REX_EXTERN(__imp__sub_@EVENTS@);
void LauncherPadEvent(int what, int milliseconds);         // in launcher_pad.cpp
void LauncherPadFrame(bool playing, int health, int grenade);

static u32 LauncherPlayer(u8* base) {
  const u32 client = REX_LOAD_U32(@ENTITY@u + @CLIENT@u);
  return client >= 0x40000000u && client < 0xC0000000u && client % 4 == 0 ? client : 0;
}

REX_HOOK_RAW(sub_@EVENTS@) {
  const u32 event = ctx.r3.u32, player = ctx.r5.u32;
  __imp__sub_@EVENTS@(ctx, base);
  if (player != 0 && player == LauncherPlayer(base)) {
    const i32 time = static_cast<i32>(REX_LOAD_U32(player + @TIME@u));
    switch (event) {
@CASES@
    default: break;
    }
  }
}

void LauncherWatchPlayer(u8* base) {
  const u32 player = LauncherPlayer(base);
  LauncherPadFrame(player != 0, player ? static_cast<i32>(REX_LOAD_U32(@ENTITY@u + @HEALTH@u)) : 0,
                   player ? static_cast<i32>(REX_LOAD_U32(player + @GRENADE@u)) : 0);
}
"""

NO_SOURCE = """
void LauncherWatchPlayer(u8*) {}
"""

# Only SDL and the C++ library, so it can be tested without a game.
CODE = r"""// Written by the launcher before each recompile.
#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <mutex>
#include <string>
#include <string_view>
#include <thread>
#include <vector>

#include <SDL3/SDL_audio.h>
#include <SDL3/SDL_gamepad.h>
#include <SDL3/SDL_init.h>

bool LauncherPadSpeaker();                     // in launcher_menu.cpp
bool LauncherPadTriggers();
bool LauncherPadLight();
double LauncherPadVolume();
void LauncherNote(const std::string& text);

namespace {

using Clock = std::chrono::steady_clock;
using Milliseconds = std::chrono::milliseconds;
constexpr int kRate = 48000;
constexpr float kTau = 6.2831853f;

// The last three are for a game that shows only the steps of a reload, at the moment they happen.
enum What { kDry, kReload, kReloadEmpty, kShell, kShot, kLastShot, kBolt, kTest, kMagazineOut, kMagazineIn, kMagazineInEmpty };

// -- sounds. Metal parts ring at a few frequencies and die away quickly, and parts that slide make noise. ---------
struct Ring {
  float frequency, loudness, fade;             // fade: seconds until it has lost most of its strength
};

class Sound {
 public:
  Sound& Hit(float at, std::initializer_list<Ring> rings, float noise = 0.25f) {
    const size_t start = Start(at, 0.35f);
    for (size_t i = start; i < data_.size(); ++i) {
      const float t = static_cast<float>(i - start) / kRate;
      const float attack = std::min(1.0f, t * 4000.0f);
      for (const Ring& ring : rings) {
        data_[i] += attack * ring.loudness * std::sin(kTau * ring.frequency * t) * std::exp(-t * 4.0f / ring.fade);
      }
      data_[i] += attack * noise * Noise() * std::exp(-t * 700.0f);
    }
    return *this;
  }
  Sound& Slide(float at, float length, float loudness, float bright) {
    const size_t start = Start(at, length), end = start + static_cast<size_t>(length * kRate);
    float low = 0.0f, lower = 0.0f;
    for (size_t i = start; i < end; ++i) {
      const float part = static_cast<float>(i - start) / static_cast<float>(end - start);
      low += bright * (Noise() - low);
      lower += 0.12f * (low - lower);
      data_[i] += loudness * (low - lower) * std::sin(part * kTau / 2.0f) * (0.75f + 0.25f * std::sin(part * 90.0f));
    }
    return *this;
  }
  std::vector<float> Done(float loudest = 0.9f) {
    float top = 0.001f;
    for (const float value : data_) {
      top = std::max(top, std::abs(value));
    }
    for (float& value : data_) {
      value *= loudest / top;
    }
    size_t length = data_.size();
    while (length > 1 && std::abs(data_[length - 1]) < 0.002f) {
      --length;
    }
    data_.resize(length);
    return std::move(data_);
  }

 private:
  size_t Start(float at, float length) {
    const auto start = static_cast<size_t>(at * kRate);
    data_.resize(std::max(data_.size(), start + static_cast<size_t>(length * kRate)));
    return start;
  }
  float Noise() {
    seed_ = seed_ * 1664525u + 1013904223u;
    return static_cast<float>(static_cast<int32_t>(seed_)) / 2147483648.0f;
  }
  std::vector<float> data_;
  uint32_t seed_ = 1;
};

struct Sounds {
  std::vector<float> dry = Sound().Hit(0.0f, {{3100, 0.5f, 0.010f}, {5200, 0.4f, 0.006f}})
                               .Hit(0.022f, {{1750, 0.8f, 0.030f}, {4300, 0.7f, 0.016f}, {7100, 0.3f, 0.010f}}, 0.5f).Done(0.8f);
  std::vector<float> magazine_out = Sound().Hit(0.0f, {{2600, 0.7f, 0.014f}, {4700, 0.5f, 0.010f}}, 0.4f)
                                        .Slide(0.012f, 0.13f, 0.9f, 0.45f).Done(0.6f);
  std::vector<float> magazine_in = Sound().Slide(0.0f, 0.09f, 0.8f, 0.35f)
                                       .Hit(0.085f, {{420, 1.0f, 0.045f}, {950, 0.8f, 0.030f}, {2400, 0.7f, 0.018f}, {5100, 0.3f, 0.010f}}, 0.6f)
                                       .Done(0.85f);
  std::vector<float> bolt = Sound().Slide(0.0f, 0.07f, 0.7f, 0.6f).Hit(0.065f, {{1500, 0.7f, 0.020f}, {3400, 0.6f, 0.014f}}, 0.5f)
                                .Slide(0.150f, 0.05f, 0.7f, 0.6f)
                                .Hit(0.195f, {{800, 1.0f, 0.040f}, {1900, 0.9f, 0.028f}, {4100, 0.6f, 0.016f}}, 0.8f).Done(0.95f);
  std::vector<float> shell = Sound().Slide(0.0f, 0.05f, 0.6f, 0.4f).Hit(0.045f, {{700, 0.9f, 0.026f}, {2100, 0.6f, 0.016f}}, 0.4f).Done(0.7f);
  std::vector<float> last = Sound().Hit(0.0f, {{1200, 0.9f, 0.030f}, {2900, 0.8f, 0.024f}, {5600, 0.4f, 0.014f}}, 0.5f).Done(0.8f);
  std::vector<float> pin = Sound().Slide(0.0f, 0.03f, 0.4f, 0.7f)
                               .Hit(0.028f, {{3900, 0.8f, 0.110f}, {6150, 0.6f, 0.085f}, {8900, 0.35f, 0.060f}}, 0.3f).Done(0.8f);
  std::vector<float> tick = Sound().Hit(0.0f, {{2150, 0.9f, 0.014f}, {3500, 0.5f, 0.009f}}, 0.2f).Done(0.7f);
  std::vector<float> hurry = Sound().Hit(0.0f, {{2900, 0.9f, 0.014f}, {4600, 0.5f, 0.009f}}, 0.2f).Done(0.9f);
};

// -- the controller -----------------------------------------------------------------------------------------------
// The first 47 bytes of its output report, after the report number.
constexpr size_t kReport = 47;
using Report = std::array<uint8_t, kReport>;
enum Place { kFlags0 = 0, kFlags1 = 1, kSpeakerVolume = 5, kAudioPath = 7, kRight = 10, kLeft = 21, kAudio2 = 37, kRed = 44 };

bool IsDualSense(SDL_JoystickID id) {
  return SDL_GetRealGamepadTypeForID(id) == SDL_GAMEPAD_TYPE_PS5;
}

// Resistance from one point of the trigger's way to another, which then gives way, like a real trigger.
void Break(uint8_t* trigger, int from, int to, int strength) {
  const int zones = 1 << from | 1 << to;
  trigger[0] = 0x25;
  trigger[1] = static_cast<uint8_t>(zones & 0xFF);
  trigger[2] = static_cast<uint8_t>(zones >> 8);
  trigger[3] = static_cast<uint8_t>(strength - 1);
}

// The same resistance from one point on.
void Push(uint8_t* trigger, int from, int strength) {
  uint32_t zones = 0, forces = 0;
  for (int i = from; i < 10; ++i) {
    zones |= 1u << i;
    forces |= static_cast<uint32_t>(strength - 1) << (3 * i);
  }
  trigger[0] = 0x21;
  trigger[1] = static_cast<uint8_t>(zones);
  trigger[2] = static_cast<uint8_t>(zones >> 8);
  for (int i = 0; i < 4; ++i) {
    trigger[3 + i] = static_cast<uint8_t>(forces >> (8 * i));
  }
}

class Pad {
 public:
  void Event(int what, int milliseconds) {
    const std::scoped_lock lock(mutex_);
    events_.push_back({what, milliseconds});
    Start();
  }
  void Frame(bool playing, int health, int grenade) {
    playing_ = playing;
    health_ = health;
    grenade_ = grenade;
    if (!started_ && playing) {
      const std::scoped_lock lock(mutex_);
      Start();
    }
  }
  std::string State() {
    const std::scoped_lock lock(mutex_);
    return state_;
  }
  void Begin() {
    const std::scoped_lock lock(mutex_);
    Start();
  }

 private:
  struct Told {
    int what, milliseconds;
  };
  struct Due {
    Clock::time_point at;
    const std::vector<float>* sound;
  };

  void Start() {
    if (!started_.exchange(true)) {
      std::thread([this] { Run(); }).detach();
    }
  }

  void Say(const std::string& text) {
    const std::scoped_lock lock(mutex_);
    if (state_ != text) {
      state_ = text;
      LauncherNote("Launcher PS5 controller: " + text);
    }
  }

  void Run() {
    Clock::time_point look{};
    for (;;) {
      const Clock::time_point now = Clock::now();
      if (now >= look) {
        look = now + Milliseconds(2000);
        Find();
      }
      std::vector<Told> told;
      {
        const std::scoped_lock lock(mutex_);
        told.swap(events_);
      }
      for (const Told& event : told) {
        Handle(event, now);
      }
      Cook(now);
      for (size_t i = 0; i < due_.size();) {
        if (now >= due_[i].at) {
          Play(*due_[i].sound);
          due_.erase(due_.begin() + static_cast<std::ptrdiff_t>(i));
        } else {
          ++i;
        }
      }
      if (pad_) {
        Send(now);
      }
      std::this_thread::sleep_for(Milliseconds(pad_ ? 4 : 50));
    }
  }

  void Find() {
    if (pad_ && !SDL_GamepadConnected(pad_)) {
      Close();
    }
    if (!pad_ && SDL_WasInit(SDL_INIT_GAMEPAD)) {
      int count = 0;
      SDL_JoystickID* ids = SDL_GetGamepads(&count);
      for (int i = 0; ids && i < count && !pad_; ++i) {
        if (IsDualSense(ids[i])) {
          pad_ = SDL_OpenGamepad(ids[i]);
          sent_ = {};
          prepared_ = false;
        }
      }
      SDL_free(ids);
    }
    if (!pad_) {
      Say("not connected");
      return;
    }
    if (LauncherPadSpeaker() && !stream_) {
      Open();
    } else if (!LauncherPadSpeaker() && stream_) {
      CloseSound();
    }
    Say(stream_ ? "connected, speaker on" : !LauncherPadSpeaker() ? "connected, speaker off"
                                        : "connected. The speaker needs the USB cable");
  }

  void Open() {
    if (!SDL_WasInit(SDL_INIT_AUDIO) && !SDL_InitSubSystem(SDL_INIT_AUDIO)) {
      return;
    }
    int count = 0;
    SDL_AudioDeviceID* ids = SDL_GetAudioPlaybackDevices(&count);
    for (int i = 0; ids && i < count && !stream_; ++i) {
      const char* name = SDL_GetAudioDeviceName(ids[i]);
      const std::string_view text = name ? name : "";
      if (text.find("DualSense") == std::string_view::npos && text.find("Wireless Controller") == std::string_view::npos) {
        continue;
      }
      // Left headphone, speaker, and the two motors, which stay still.
      const SDL_AudioSpec spec{SDL_AUDIO_F32, 4, kRate};
      stream_ = SDL_OpenAudioDeviceStream(ids[i], &spec, nullptr, nullptr);
      if (stream_ && !SDL_ResumeAudioStreamDevice(stream_)) {
        CloseSound();
      }
      prepared_ = false;
    }
    SDL_free(ids);
  }

  void CloseSound() {
    SDL_DestroyAudioStream(stream_);
    stream_ = nullptr;
  }

  void Close() {
    if (stream_) {
      CloseSound();
    }
    SDL_CloseGamepad(pad_);
    pad_ = nullptr;
  }

  void Later(Clock::time_point now, double milliseconds, const std::vector<float>& sound) {
    due_.push_back({now + Milliseconds(static_cast<int>(milliseconds)), &sound});
  }

  void Handle(const Told& event, Clock::time_point now) {
    const double length = std::clamp(event.milliseconds, 600, 8000);
    switch (event.what) {
      case kDry:
        if (now - last_dry_ > Milliseconds(120)) {               // the game repeats it while the trigger is held
          Later(now, 0, sounds_.dry);
        }
        last_dry_ = now;
        empty_ = true;
        break;
      case kReload:
      case kReloadEmpty:
        due_.clear();
        Later(now, length * 0.18, sounds_.magazine_out);
        Later(now, length * 0.55, sounds_.magazine_in);
        if (event.what == kReloadEmpty) {
          Later(now, length * 0.80, sounds_.bolt);
        }
        empty_ = false;
        break;
      case kMagazineOut:
        Later(now, std::clamp(event.milliseconds, 0, 2000), sounds_.magazine_out);
        break;
      case kMagazineIn:
      case kMagazineInEmpty:
        due_.clear();
        Later(now, 0, sounds_.magazine_in);
        if (event.what == kMagazineInEmpty) {
          Later(now, 260, sounds_.bolt);
        }
        empty_ = false;
        break;
      case kShell:
        Later(now, 0, sounds_.shell);
        empty_ = false;
        break;
      case kBolt:
        Later(now, 60, sounds_.bolt);
        break;
      case kLastShot:
        Later(now, 40, sounds_.last);
        empty_ = true;
        break;
      case kShot:
        empty_ = false;
        break;
      default:
        Later(now, 0, sounds_.magazine_out);
        Later(now, 450, sounds_.magazine_in);
        Later(now, 800, sounds_.bolt);
        break;
    }
  }

  // The time left on a grenade in the hand. It counts down only while the player holds it.
  void Cook(Clock::time_point now) {
    const int left = playing_ ? grenade_.load() : 0;
    if (left > 0 && cook_ <= 0) {
      Later(now, 0, sounds_.pin);
      next_tick_ = left - 1000;
    } else if (left > 0 && left < cook_ && left <= next_tick_) {
      Later(now, 0, left <= 1600 ? sounds_.hurry : sounds_.tick);
      next_tick_ = left - (left <= 1600 ? 250 : left <= 2600 ? 500 : 1000);
      flash_ = now + Milliseconds(90);
    }
    cook_ = left;
  }

  void Play(const std::vector<float>& sound) {
    if (!stream_) {
      return;
    }
    // One sound at a time would cut a click off, so they are added up in the part that has not been played yet.
    const Clock::time_point now = Clock::now();
    if (now >= mixed_until_) {
      mix_.clear();
      SDL_ClearAudioStream(stream_);
    } else {
      const auto rest = static_cast<size_t>(std::chrono::duration<double>(mixed_until_ - now).count() * kRate);
      mix_.erase(mix_.begin(), mix_.end() - static_cast<std::ptrdiff_t>(std::min(rest, mix_.size())));
      SDL_ClearAudioStream(stream_);
    }
    mix_.resize(std::max(mix_.size(), sound.size()));
    for (size_t i = 0; i < sound.size(); ++i) {
      mix_[i] += sound[i];
    }
    std::vector<float> frames(mix_.size() * 4);
    for (size_t i = 0; i < mix_.size(); ++i) {
      frames[i * 4 + 1] = std::clamp(mix_[i], -1.0f, 1.0f);
    }
    SDL_PutAudioStreamData(stream_, frames.data(), static_cast<int>(frames.size() * sizeof(float)));
    mixed_until_ = now + std::chrono::duration_cast<Clock::duration>(std::chrono::duration<double>(static_cast<double>(mix_.size()) / kRate));
  }

  // Tells the controller only what changed, so the vibration, which the game controls, is left alone.
  void Send(Clock::time_point now) {
    Report next{};
    const bool playing = playing_;
    if (LauncherPadTriggers() && playing) {
      if (!empty_) {
        Break(&next[kRight], 3, 5, 5);
      } else {
        next[kRight] = 0x05;
      }
      Push(&next[kLeft], 3, 2);
    } else {
      next[kRight] = next[kLeft] = 0x05;
    }
    if (LauncherPadLight() && playing) {
      const float life = std::clamp(static_cast<float>(health_) / 100.0f, 0.0f, 1.0f);
      const float beat = life < 0.35f ? 0.35f + 0.65f * std::abs(std::sin(std::chrono::duration<float>(now.time_since_epoch()).count() * 5.0f)) : 1.0f;
      next[kRed] = static_cast<uint8_t>(255.0f * std::min(1.0f, 2.0f * (1.0f - life)) * beat);
      next[kRed + 1] = static_cast<uint8_t>(200.0f * std::min(1.0f, 2.0f * life) * beat);
      if (now < flash_) {
        next[kRed] = 255;
        next[kRed + 1] = next[kRed + 2] = 160;
      }
    } else {
      next[kRed + 2] = 64;                     // the usual blue
    }
    next[kSpeakerVolume] = static_cast<uint8_t>(0x3D + std::lround(std::clamp(LauncherPadVolume(), 0.0, 1.0) * (0x64 - 0x3D)));

    Report report{};
    const auto differs = [&](size_t from, size_t count) {
      return !prepared_ || !std::equal(next.begin() + static_cast<std::ptrdiff_t>(from), next.begin() + static_cast<std::ptrdiff_t>(from + count),
                                       sent_.begin() + static_cast<std::ptrdiff_t>(from));
    };
    const auto take = [&](size_t from, size_t count) {
      std::copy_n(next.begin() + static_cast<std::ptrdiff_t>(from), count, report.begin() + static_cast<std::ptrdiff_t>(from));
    };
    if (differs(kRight, 11)) {
      report[kFlags0] |= 0x04;
      take(kRight, 11);
    }
    if (differs(kLeft, 11)) {
      report[kFlags0] |= 0x08;
      take(kLeft, 11);
    }
    if (now >= next_light_ && differs(kRed, 3) && (LauncherPadLight() || lit_)) {
      next_light_ = now + Milliseconds(60);    // often enough for the pulse, without crowding Bluetooth
      report[kFlags1] |= 0x04;
      take(kRed, 3);
      lit_ = LauncherPadLight();
    }
    if (stream_ && differs(kSpeakerVolume, 1)) {
      report[kFlags0] |= 0x20 | 0x80;          // the volume, and that the right channel goes to the speaker
      report[kFlags1] |= 0x80;
      report[kSpeakerVolume] = next[kSpeakerVolume];
      report[kAudioPath] = 0x30;
      report[kAudio2] = 0x02;
    }
    if (report[kFlags0] == 0 && report[kFlags1] == 0) {
      return;
    }
    if ((report[kFlags1] & 0x04) == 0) {
      std::copy_n(sent_.begin() + kRed, 3, next.begin() + kRed);         // what the controller shows now
    }
    if (SDL_SendGamepadEffect(pad_, report.data(), static_cast<int>(report.size()))) {
      sent_ = next;
      prepared_ = true;
    }
  }

  const Sounds sounds_;
  std::mutex mutex_;
  std::vector<Told> events_;
  std::string state_ = "not looked for yet";
  std::atomic<bool> started_{false}, playing_{false};
  std::atomic<int> health_{100}, grenade_{0};

  SDL_Gamepad* pad_ = nullptr;
  SDL_AudioStream* stream_ = nullptr;
  std::vector<Due> due_;
  std::vector<float> mix_;
  Clock::time_point mixed_until_{}, last_dry_{}, flash_{}, next_light_{};
  Report sent_{};
  int cook_ = 0, next_tick_ = 0;
  bool empty_ = false, prepared_ = false, lit_ = false;
};

Pad& ThePad() {
  static Pad& pad = *new Pad;                  // its thread runs until the program ends
  return pad;
}

}  // namespace

void LauncherPadEvent(int what, int milliseconds) {
  ThePad().Event(what, milliseconds);
}

void LauncherPadFrame(bool playing, int health, int grenade) {
  ThePad().Frame(playing, health, grenade);
}

void LauncherPadTest() {
  ThePad().Event(kTest, 0);
}

std::string LauncherPadState() {
  ThePad().Begin();
  return ThePad().State();
}
"""

NO_CODE = """// Written by the launcher before each recompile. The launcher does not know this game's weapons.
#include <string>

void LauncherPadTest() {}

std::string LauncherPadState() {
  return {};
}
"""
