"""Even frame pacing for Call of Duty games of the console generation.

These games wait for the next refresh of the TV before they show a frame. On a 165 Hz screen a frame that is
a little late then takes twice as long as the one before, and the picture stutters although the average is high.
The code below takes the game off that schedule. The SDK's present thread keeps the beat, the game stays one
frame ahead of it, and a rate the PC cannot hold is exchanged for the next lower one it can.
"""
from __future__ import annotations

# Direct3D's present function in each known build of the library, by shape, and where its device keeps the
# present interval.
PRESENTS = {
    "94bf77b938772e69af570d92f320ab2b8b6de1d6": 13596,       # World at War
    "a05ffcac179e9267040070aa916186c9abfb8e22": 13872,       # Modern Warfare 3
}
# The function that adds a line of text to the game's command queue.
COMMANDS = ("445d43d65ccc083053acc2aa288a3716e94135aa",      # World at War
            "6498a01696151035af10c2732158391e90ebe007")      # Modern Warfare 3

# Chooses the frame rate. It knows no clock and no SDK, so it can be tested by itself.
GOVERNOR = """
#include <algorithm>
#include <cmath>
#include <deque>
#include <vector>

class Governor {
 public:
  // The rates to choose from, fastest first. Without adaptive sync only whole fractions of the refresh rate look
  // even. With it any rate does, and the fastest stays just under the refresh rate so that nothing queues up.
  void Configure(double refresh, bool adaptive, double cap) {
    refresh = std::clamp(refresh, 24.0, 1000.0);
    if (refresh == refresh_ && adaptive == adaptive_ && cap == cap_) {
      return;
    }
    refresh_ = refresh;
    adaptive_ = adaptive;
    cap_ = cap;
    rates_.clear();
    const double top = adaptive ? refresh - refresh * refresh / 3600.0 : refresh;
    if (adaptive) {
      rates_.push_back(top);
      for (const double rate : {240.0, 200.0, 165.0, 144.0, 120.0, 100.0, 90.0, 75.0, 60.0, 50.0, 40.0, 30.0}) {
        if (rate < top * 0.96) {
          rates_.push_back(rate);
        }
      }
    } else {
      for (int divisor = 1; divisor <= 8 && (divisor == 1 || refresh / divisor >= 24.0); ++divisor) {
        rates_.push_back(refresh / divisor);
      }
    }
    if (cap > 0.0) {
      const double slowest = rates_.back();
      std::erase_if(rates_, [&](double rate) { return rate > cap * 1.01; });
      if (adaptive && (rates_.empty() || rates_.front() < cap * 0.99)) {
        rates_.insert(rates_.begin(), std::min(cap, top));
      }
      if (rates_.empty()) {
        rates_.push_back(std::min(cap, slowest));
      }
    }
    level_ = 0;
    hold_ = kFirstHold;
    Restart();
  }

  double Rate() const { return rates_.empty() ? 60.0 : rates_[level_]; }
  // The display's own refresh keeps the beat at the full rate, and a timer at every other one.
  bool ByDisplay() const { return !adaptive_ && level_ == 0 && (cap_ <= 0.0 || cap_ >= refresh_ * 0.99); }

  // Tells it how long the last frame took, in seconds.
  void Frame(double seconds) {
    if (rates_.empty()) {
      return;
    }
    const double period = 1.0 / Rate();
    if (seconds > 0.25) {                      // a level loads, or the game was paused
      Restart();
      return;
    }
    const bool hitch = seconds > std::max(0.05, period * 4);       // one long stop says nothing about the rate
    clock_ += seconds;
    if (clock_ < 0.0) {
      return;
    }
    if (!hitch) {
      frames_.push_back({clock_, seconds, seconds > period * 1.3});
      late_ += frames_.back().late;
      total_ += seconds;
    }
    while (!frames_.empty() && clock_ - frames_.front().at > kWindow) {
      late_ -= frames_.front().late;
      total_ -= frames_.front().seconds;
      frames_.pop_front();
    }
    const double held = clock_ - changed_;
    const double share = frames_.empty() ? 0.0 : static_cast<double>(late_) / static_cast<double>(frames_.size());
    const double average = frames_.empty() ? period : total_ / static_cast<double>(frames_.size());
    const bool slow = share > 0.06 || (adaptive_ && average > period * 1.03);
    if (held >= kWindow && slow && level_ + 1 < rates_.size()) {
      const bool failed = tried_ && held < 6.0;                  // the faster rate did not last
      size_t next = level_ + 1;
      while (!failed && next + 1 < rates_.size() && 1.0 / rates_[next] < average * 1.02) {
        ++next;
      }
      if (failed) {                            // so wait longer before the next try
        hold_ = std::min(hold_ * 2.0, kLongestHold);
      }
      tried_ = false;
      Change(next);
    } else if (level_ > 0 && held >= hold_ && !slow) {
      tried_ = true;
      Change(level_ - 1);
    } else if (tried_ && held > 20.0) {
      tried_ = false;
      hold_ = kFirstHold;
    }
  }

 private:
  static constexpr double kWindow = 1.2, kFirstHold = 10.0, kLongestHold = 240.0;
  struct Entry {
    double at, seconds;
    bool late;
  };

  void Restart() {
    frames_.clear();
    late_ = 0;
    total_ = 0.0;
    clock_ = -0.5;                             // the first moments of a level are always uneven
    changed_ = 0.0;
  }
  void Change(size_t level) {
    level_ = level;
    frames_.clear();
    late_ = 0;
    total_ = 0.0;
    changed_ = clock_;
  }

  std::vector<double> rates_;
  std::deque<Entry> frames_;
  size_t level_ = 0;
  size_t late_ = 0;
  double refresh_ = 0.0, cap_ = 0.0, total_ = 0.0, clock_ = 0.0, changed_ = 0.0, hold_ = kFirstHold;
  bool adaptive_ = false, tried_ = false;
};
"""

# Everything that needs the system's own headers, apart from the SDK's.
SYSTEM_SOURCE = """// Written by the launcher before each recompile.

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>

#include <cstdlib>
#include <cwchar>
#include <utility>

#include <tlhelp32.h>
#ifdef _MSC_VER
#pragma comment(lib, "user32.lib")
#endif
#endif

// The refresh rate of the screen the window is on, or 0 when it is not known.
double LauncherScreenRate(void* window) {
#ifdef _WIN32
  if (!window) {
    return 0.0;
  }
  MONITORINFOEXW monitor{};
  monitor.cbSize = sizeof(monitor);
  DEVMODEW mode{};
  mode.dmSize = sizeof(mode);
  if (GetMonitorInfoW(MonitorFromWindow(static_cast<HWND>(window), MONITOR_DEFAULTTONEAREST),
                      reinterpret_cast<MONITORINFO*>(&monitor)) &&
      EnumDisplaySettingsW(monitor.szDevice, ENUM_CURRENT_SETTINGS, &mode) && mode.dmDisplayFrequency > 1) {
    return static_cast<double>(mode.dmDisplayFrequency);
  }
#else
  (void)window;
#endif
  return 0.0;
}

// Gives the window, and with it the taskbar, the game's own picture. `picture` is a PNG file in memory.
void LauncherWindowPicture(void* window, const unsigned char* picture, unsigned size) {
#ifdef _WIN32
  if (!window) {
    return;
  }
  const HWND place = static_cast<HWND>(window);
  const UINT dpi = GetDpiForWindow(place);
  for (const auto& [which, metric] : {std::pair{ICON_BIG, SM_CXICON}, std::pair{ICON_SMALL, SM_CXSMICON}}) {
    const int side = GetSystemMetricsForDpi(metric, dpi ? dpi : 96);
    // The icon belongs to the window from here on and lives as long as the program.
    const HICON icon = CreateIconFromResourceEx(const_cast<unsigned char*>(picture), size, TRUE, 0x00030000, side, side, LR_DEFAULTCOLOR);
    if (icon) {
      PostMessageW(place, WM_SETICON, static_cast<WPARAM>(which), reinterpret_cast<LPARAM>(icon));
    }
  }
#else
  (void)window, (void)picture, (void)size;
#endif
}

// While it preloads shaders the program has a window that nobody sees.
void LauncherHideWindow(void* window) {
#ifdef _WIN32
  if (window) {
    ShowWindow(static_cast<HWND>(window), SW_HIDE);
  }
#else
  (void)window;
#endif
}

// Lets the game run before background programs, and the shader compilers after the game.
void LauncherTuneProcess() {
#ifdef _WIN32
  if (std::getenv("XENO360_PRELOAD")) {
    return;                                    // the launcher started it behind everything else
  }
  SetPriorityClass(GetCurrentProcess(), ABOVE_NORMAL_PRIORITY_CLASS);
  const HANDLE threads = CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0);
  if (threads == INVALID_HANDLE_VALUE) {
    return;
  }
  using GetDescription = HRESULT(WINAPI*)(HANDLE, PWSTR*);
  const auto describe = reinterpret_cast<GetDescription>(
      reinterpret_cast<void*>(GetProcAddress(GetModuleHandleW(L"kernel32.dll"), "GetThreadDescription")));
  THREADENTRY32 entry{};
  entry.dwSize = sizeof(entry);
  for (BOOL more = describe && Thread32First(threads, &entry); more; more = Thread32Next(threads, &entry)) {
    if (entry.th32OwnerProcessID != GetCurrentProcessId()) {
      continue;
    }
    const HANDLE thread = OpenThread(THREAD_QUERY_LIMITED_INFORMATION | THREAD_SET_INFORMATION, FALSE, entry.th32ThreadID);
    if (!thread) {
      continue;
    }
    PWSTR name = nullptr;
    if (SUCCEEDED(describe(thread, &name)) && name) {
      if (wcsstr(name, L"Pipelines") || wcsstr(name, L"Storage writer") || wcsstr(name, L"Shader Translation")) {
        SetThreadPriority(thread, THREAD_PRIORITY_BELOW_NORMAL);
      } else if (wcsstr(name, L"GPU Commands") || wcsstr(name, L"GPU VSync")) {
        SetThreadPriority(thread, THREAD_PRIORITY_ABOVE_NORMAL);
      }
      LocalFree(name);
    }
    CloseHandle(thread);
  }
  CloseHandle(threads);
#endif
}
"""

SOURCE = """
#include <atomic>
#include <chrono>
#include <mutex>
#include <string>
#include <string_view>
#include <rex/gpu/graphics_system.h>
#include <rex/logging/log_category.h>
#include <rex/platform/thread.h>
#include <rex/ppc/hook.h>
#include <rex/ui/ui_system.h>
@GOVERNOR@
@HEAD@double LauncherScreenRate(void* window);       // in launcher_system.cpp
void LauncherTuneProcess();
void LauncherWatchPlayer(u8* base);            // below, for the controller
bool LauncherPacing();                         // in launcher_menu.cpp
bool LauncherAdaptiveSync();
double LauncherFrameCap();
double LauncherDefaultScreenRate();
void LauncherPacingResult(double target, double average, double slowest);

namespace launcher_pacing {

using Clock = std::chrono::steady_clock;

double Seconds(Clock::duration time) { return std::chrono::duration<double>(time).count(); }

@COMMAND@class Pacer {
 public:
@BEFORE@
  // After it. Returns when the game may start on the next frame.
  void After() {
    rex::gpu::IGraphicsSystem* graphics = REX_GRAPHICS();
    if (!graphics) {
      return;
    }
    if (!active_) {
      Limit(*graphics, LauncherFrameCap());
      return;
    }
    Clock::time_point now = Clock::now();
    if (now >= next_look_) {
      next_look_ = now + std::chrono::seconds(1);
      double rate = 0.0;
      if (const rex::ui::IUISystem* ui = REX_UI()) {
        if (const auto window = ui->GetNativeWindow()) {
          rate = LauncherScreenRate(window->window);
        }
      }
      governor_.Configure(rate > 0.0 ? rate : LauncherDefaultScreenRate(), LauncherAdaptiveSync(), LauncherFrameCap());
    }

    // The game stays one frame ahead of the screen: it goes on once the frame before this one was taken.
    const Clock::time_point give_up = now + std::chrono::milliseconds(stopped_ >= 3 ? 16 : 100);
    u64 shown = graphics->GetFrameStats().frame_count;
    while (shown == shown_ && now < give_up) {
      rex::platform::SleepFor(std::chrono::microseconds(300));
      shown = graphics->GetFrameStats().frame_count;
      now = Clock::now();
    }
    stopped_ = shown == shown_ ? stopped_ + 1 : 0;               // the window is minimized
    shown_ = shown;

    if (last_ != Clock::time_point{}) {
      const double seconds = Seconds(now - last_);
      if (stopped_ == 0) {
        governor_.Frame(seconds);
        Count(now, seconds);
      }
    }
    last_ = now;
    Limit(*graphics, governor_.ByDisplay() ? 0.0 : governor_.Rate());
  }

 private:
  void Limit(rex::gpu::IGraphicsSystem& graphics, double rate) {
    auto& limit = graphics.GetSettings().frame_limit;
    if (std::abs(limit.Get() - rate) > 0.001) {
      (void)limit.Set(rate);
    }
  }

  // One line in the log for every 15 seconds of play, and the numbers for the menu.
  void Count(Clock::time_point now, double seconds) {
    if (seconds > 0.25) {
      times_.clear();
      counted_ = now;
      return;
    }
    times_.push_back(static_cast<float>(seconds));
    const double span = Seconds(now - counted_);
    if (span < 2.0) {
      return;
    }
    counted_ = now;
    std::ranges::sort(times_);
    double total = 0.0;
    for (const float time : times_) {
      total += time;
    }
    const size_t slow = std::max<size_t>(1, times_.size() / 100);
    double worst = 0.0;
    for (size_t i = times_.size() - slow; i < times_.size(); ++i) {
      worst += times_[i];
    }
    const double average = static_cast<double>(times_.size()) / total;
    const double slowest = static_cast<double>(slow) / worst;
    const double longest = static_cast<double>(times_.back()) * 1000.0;
    LauncherPacingResult(governor_.Rate(), average, slowest);
    longest_ = std::max(longest_, longest);
    if (++reports_ % 8 == 0) {
      REXLOG_INFO("Launcher pacing: holding {:.1f} fps, average {:.1f}, slowest 1% {:.1f}, longest frame {:.0f} ms",
                  governor_.Rate(), average, slowest, longest_);
      longest_ = 0.0;
    }
    times_.clear();
  }

  Governor governor_;
  std::vector<float> times_;
  Clock::time_point first_{}, last_{}, next_look_{}, next_command_{}, next_tune_{}, counted_{};
  u64 shown_ = 0, frames_ = 0;
  u32 own_interval_ = 0;
  int stopped_ = 0, tunes_ = 0, reports_ = 0;
  double longest_ = 0.0;
  bool active_ = false, commanded_ = false;
};

}  // namespace launcher_pacing

@HOOK@"""


HEAD = """REX_EXTERN(__imp__sub_@PRESENT@);
REX_EXTERN(__imp__sub_@COMMANDS@);
"""

COMMAND = """// Sends one command to the game. The text goes into unused guest stack, far enough below the caller to be safe.
void Command(PPCContext& ctx, u8* base, std::string_view text) {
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
  __imp__sub_@COMMANDS@(ctx, base);
  ctx = saved;
}

"""

BEFORE = """  // Before the game hands over a frame.
  void Before(PPCContext& ctx, u8* base) {
    const Clock::time_point now = Clock::now();
    const u32 interval = ctx.r3.u32 + @INTERVAL@u;
    const bool on = LauncherPacing();
    LauncherCheatsFrame(&ctx, base, [](void* context, u8* memory, const char* text) {
      Command(*static_cast<PPCContext*>(context), memory, text);
    });
    LauncherWatchPlayer(base);
    if (frames_++ == 0) {
      first_ = now;
    }
    if (on) {
      if (!active_) {
        own_interval_ = REX_LOAD_U32(interval);
        active_ = true;
        next_command_ = std::max(now, first_ + std::chrono::seconds(8));
      }
      REX_STORE_U32(interval, 0x80000000u);    // show a frame as soon as it is drawn, not at the TV's next refresh
      // The game's own limiter, and its counting of refreshes. Its command queue has to exist first, and the
      // logos are shown before that.
      if (now >= next_command_ && frames_ > 120) {
        commanded_ = true;
        Command(ctx, base, "com_maxfps 0\\n");
        Command(ctx, base, "r_vsync 0\\n");
        next_command_ = now + std::chrono::seconds(30);          // a profile that loads later can set them again
      }
    } else if (active_) {
      REX_STORE_U32(interval, own_interval_);
      if (commanded_) {
        Command(ctx, base, "reset com_maxfps\\n");
        Command(ctx, base, "reset r_vsync\\n");
        commanded_ = false;
      }
      active_ = false;
    }
    if (tunes_ < 3 && now >= next_tune_) {     // the first shader threads end once the saved shaders are loaded
      LauncherTuneProcess();
      next_tune_ = now + std::chrono::seconds(20);
      ++tunes_;
    }
  }
"""

HOOK = """REX_HOOK_RAW(sub_@PRESENT@) {
  static launcher_pacing::Pacer pacer;
  static std::mutex one_at_a_time;             // loading screens show their frames from another thread
  std::unique_lock lock(one_at_a_time, std::try_to_lock);
  if (lock.owns_lock()) {
    pacer.Before(ctx, base);
  }
  __imp__sub_@PRESENT@(ctx, base);
  if (lock.owns_lock()) {
    pacer.After();
  }
}
"""


def source(found: dict | None, before=BEFORE, hook=HOOK, head=HEAD) -> str:
    """`found` is what engine.scan located. Another engine brings its own parts instead."""
    text = SOURCE.replace("@GOVERNOR@", GOVERNOR).replace("@HEAD@", head).replace("@HOOK@", hook).replace("@BEFORE@", before)
    text = text.replace("@COMMAND@", COMMAND if found else "")
    for key, value in (found or {}).items():
        text = text.replace(f"@{key.upper()}@", str(value))
    return text
