"""The menu inside the game. It is generated from the launcher's own options, so both show the same things."""
from __future__ import annotations

import json

from . import pcinput
from .settings import KEYS, OPTIONS, PAGES, PC_KEYS, PRESETS, BY_ID

# In the game these exist from the start or not at all, so the menu can only show their value.
SKIP = {"menu_key"}


def _text(value) -> str:
    """A value the way the runtime writes it."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _quote(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


def _list(items) -> str:
    return "{" + ", ".join(_quote(_text(i)) for i in items) + "}"


def source(name: str, supports: set[str], uses: dict[str, str] | None = None) -> str:
    """`uses` says what buttons of the controller do in this game, where that is known."""
    rows = []
    for option in OPTIONS:
        if option.id in SKIP or not option.fits(supports):
            continue
        low, high, _ = option.span
        choices = ", ".join(f"{{{_quote(text)}, {_list(option.values(value))}}}" for text, value in option.choices)
        kind = {"toggle": "Kind::kToggle", "slider": "Kind::kSlider"}.get(option.kind, "Kind::kChoice")
        rows.append(f"      {{{_quote(option.page)}, {_quote(option.label)}, {_quote(option.help)}, {_list(option.keys)}, {kind}, "
                    f"{{{choices}}}, {float(low)}f, {float(high)}f, {str(option.percent).lower()}, {_quote(option.unit)}}},")
    presets = []
    for preset, values in PRESETS.items():
        pairs = [f"{{{_quote(key)}, {_quote(_text(v))}}}" for option_id, value in values.items()
                 for key, v in zip(BY_ID[option_id].keys, BY_ID[option_id].values(value))]
        presets.append(f"      {{{_quote(preset)}, {{{', '.join(pairs)}}}}},")
    keys = [f"      {{{_quote(key if '.' in key else 'hid.' + key)}, {_quote((uses or {}).get(key, use))}, {_quote(button)}, {_quote(default)}}},"
            for key, use, button, default in (PC_KEYS if "pc" in supports else KEYS)]
    text = SOURCE
    for mark, value in (("PAGES", _list(PAGES)), ("OPTIONS", "\n".join(rows)), ("PRESETS", "\n".join(presets)),
                        ("KEYS", "\n".join(keys)), ("NAME", _quote(name)), ("WHEEL", "true" if "pc" in supports else "false"), ("PC_KEYS", pcinput.declarations()), ("PC_GETTERS", pcinput.getters())):
        text = text.replace(f"@{mark}@", value)
    for key, _, mark in AUTOPILOT:
        text = text.replace(f"@{mark}@", f"'{key}'")
    return text


# What presses the buttons while a game preloads its shaders: (key, setting that maps it to a button, name in the code above).
AUTOPILOT = (("A", "keybind_a", "A"), ("S", "keybind_start", "START"), ("D", "keybind_dpad_down", "DOWN"), ("R", "keybind_dpad_right", "RIGHT"),
             ("W", "keybind_lstick_up", "WALK"), ("L", "keybind_rstick_right", "LOOK"), ("F", "keybind_right_trigger", "FIRE"),
             ("X", "keybind_x", "USE"))


OLD_CLASS = 'GetRecompiledModule()) {}\n};'
CHECK = '''  // The launcher's check of a finished program needs no window, sound or controller.
  rex::AppSysRequirements GetRequirements() const override {
    return LauncherChecking() ? rex::AppSysRequirements{} : TitleApp::GetRequirements();
  }
'''
QUIET = '''  // While it preloads shaders nobody looks at the program, so it does not ask anything when it ends.
  rex::platform::CrashReporterOptions GetCrashOptions() override {
    auto options = TitleApp::GetCrashOptions();
    options.show_dialog = options.show_dialog && !LauncherPreloading();
    return options;
  }
  void OnTitleExit(rex::kernel::TitleExitReason reason) override {
    if (LauncherPreloading()) {
      rex::app::RequestShutdown(0);
    } else {
      TitleApp::OnTitleExit(reason);
    }
  }
'''
NEW_CLASS = '''GetRecompiledModule()) {}

 protected:
  // Added by the launcher: its own settings and the menu inside the game.
''' + CHECK + QUIET + '''  rex::Result<void> OnConfigure(rex::SettingsRegistry& settings) override {
    REX_TRY_VOID(TitleApp::OnConfigure(settings));
    return LauncherAddSettings(settings);
  }
  rex::Result<void> OnTitleLaunch(rex::kernel::TitleRuntime& title) override {
    REX_TRY_VOID(TitleApp::OnTitleLaunch(title));
    LauncherStartCheats(title);
    return rex::Ok();
  }
  rex::Result<void> OnInit() override {
    REX_TRY_VOID(TitleApp::OnInit());
    if (!LauncherChecking()) {
      LauncherAddMenu(GetUI());
    }
    return rex::Ok();
  }
};'''
# main.cpp as earlier versions of the launcher left it
CHECKED_CLASS = NEW_CLASS.replace(QUIET, "")
UNCHECKED_CLASS = CHECKED_CLASS.replace(CHECK, "").replace('''    if (!LauncherChecking()) {
      LauncherAddMenu(GetUI());
    }
''', "    LauncherAddMenu(GetUI());\n")
LAST_CLASS = UNCHECKED_CLASS.replace('''  rex::Result<void> OnTitleLaunch(rex::kernel::TitleRuntime& title) override {
    REX_TRY_VOID(TitleApp::OnTitleLaunch(title));
    LauncherStartCheats(title);
    return rex::Ok();
  }
''', "")
DECLARATIONS = '''namespace rex::ui {
class IUISystem;
}
rex::Result<void> LauncherAddSettings(rex::SettingsRegistry& settings);
void LauncherAddMenu(rex::ui::IUISystem& ui);
void LauncherStartCheats(rex::kernel::TitleRuntime& title);
bool LauncherChecking();
bool LauncherPreloading();

class '''
CHECKED_DECLARATIONS = DECLARATIONS.replace("bool LauncherPreloading();\n", "")
UNCHECKED_DECLARATIONS = CHECKED_DECLARATIONS.replace("bool LauncherChecking();\n", "")
LAST_DECLARATIONS = UNCHECKED_DECLARATIONS.replace("void LauncherStartCheats(rex::kernel::TitleRuntime& title);\n", "").removesuffix("class ")


def add_to_main(text: str) -> str:
    """The project's main.cpp with the menu added. Returned unchanged when the class is not the SDK's own."""
    if "LauncherPreloading" in text:
        return text
    before = text
    for klass, declarations in ((CHECKED_CLASS, CHECKED_DECLARATIONS.removesuffix("class ")),
                                (UNCHECKED_CLASS, UNCHECKED_DECLARATIONS.removesuffix("class ")), (LAST_CLASS, LAST_DECLARATIONS)):
        text = text.replace(klass, OLD_CLASS).replace(declarations, "")
    if text.count(OLD_CLASS) != 1 or text.count("\nclass ") != 1:
        return before
    return text.replace(OLD_CLASS, NEW_CLASS).replace("\nclass ", "\n" + DECLARATIONS, 1)


SOURCE = r"""// Written by the launcher before each recompile.

#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <memory>
#include <optional>
#include <set>
#include <string>
#include <string_view>
#include <thread>
#include <vector>

#include <SDL3/SDL_video.h>
#include <imgui.h>
#include <rex/app/app.h>
#include <rex/hid/input_system.h>
#include <rex/input_keys.h>
#include <rex/kernel/heap.h>
#include <rex/kernel/title_runtime.h>
#include <rex/logging/log_category.h>
#include <rex/result.h>
#include <rex/setting.h>
#include <rex/settings_registry.h>
#include <rex/ui/ui_system.h>
#include <rex/ui/window.h>

#include "launcher_cheats.h"

void LauncherPadTest();                        // in launcher_pad.cpp
std::string LauncherPadState();
void LauncherWindowPicture(void* window, const unsigned char* picture, unsigned size);         // in launcher_system.cpp
void LauncherHideWindow(void* window);

namespace {

enum class Kind { kToggle, kSlider, kChoice };

struct Choice {
  const char* label;
  std::vector<const char*> values;             // one for each setting the option controls
};

struct Row {
  const char* page;
  const char* label;
  const char* help;
  std::vector<const char*> names;
  Kind kind;
  std::vector<Choice> choices;
  float low, high;
  bool percent;
  const char* unit;
};

struct Preset {
  const char* label;
  std::vector<std::pair<const char*, const char*>> values;
};

struct Bind {
  const char* name;
  const char* use;
  const char* button;
  const char* keys;
};

const std::vector<const char*>& Pages() {
  static const std::vector<const char*> pages = @PAGES@;
  return pages;
}

const std::vector<Row>& Rows() {
  static const std::vector<Row> rows = {
@OPTIONS@
  };
  return rows;
}

const std::vector<Preset>& Presets() {
  static const std::vector<Preset> presets = {
@PRESETS@
  };
  return presets;
}

const std::vector<Bind>& Binds() {
  static const std::vector<Bind> binds = {
@KEYS@
  };
  return binds;
}

struct KeyName {
  ImGuiKey key;
  const char* name;                            // as hid.keybind_* settings spell it
  const char* shown;
};

constexpr KeyName kKeys[] = {
    {ImGuiKey_Space, "Space", "Space"}, {ImGuiKey_Enter, "Return", "Enter"}, {ImGuiKey_Escape, "Escape", "Escape"},
    {ImGuiKey_Tab, "Tab", "Tab"}, {ImGuiKey_Backspace, "Backspace", "Backspace"}, {ImGuiKey_Delete, "Delete", "Delete"},
    {ImGuiKey_Insert, "Insert", "Insert"}, {ImGuiKey_Home, "Home", "Home"}, {ImGuiKey_End, "End", "End"},
    {ImGuiKey_PageUp, "PageUp", "Page up"}, {ImGuiKey_PageDown, "PageDown", "Page down"},
    {ImGuiKey_LeftArrow, "Left", "Arrow left"}, {ImGuiKey_RightArrow, "Right", "Arrow right"},
    {ImGuiKey_UpArrow, "Up", "Arrow up"}, {ImGuiKey_DownArrow, "Down", "Arrow down"},
    {ImGuiKey_LeftShift, "LShift", "Left Shift"}, {ImGuiKey_RightShift, "RShift", "Right Shift"},
    {ImGuiKey_LeftCtrl, "LCtrl", "Left Ctrl"}, {ImGuiKey_RightCtrl, "RCtrl", "Right Ctrl"},
    {ImGuiKey_LeftAlt, "LAlt", "Left Alt"}, {ImGuiKey_RightAlt, "RAlt", "Right Alt"},
    {ImGuiKey_CapsLock, "CapsLock", "Caps Lock"}, {ImGuiKey_GraveAccent, "Backtick", "`"},
    {ImGuiKey_Minus, "Minus", "-"}, {ImGuiKey_Equal, "Plus", "="}, {ImGuiKey_LeftBracket, "LBracket", "["},
    {ImGuiKey_RightBracket, "RBracket", "]"}, {ImGuiKey_Backslash, "Backslash", "\\"},
    {ImGuiKey_Semicolon, "Semicolon", ";"}, {ImGuiKey_Apostrophe, "Quote", "'"}, {ImGuiKey_Comma, "Comma", ","},
    {ImGuiKey_Period, "Period", "."}, {ImGuiKey_Slash, "Slash", "/"},
};
constexpr KeyName kMouse[] = {
    {ImGuiKey_None, "LMB", "Left mouse"}, {ImGuiKey_None, "RMB", "Right mouse"}, {ImGuiKey_None, "MMB", "Middle mouse"},
    {ImGuiKey_None, "Mouse4", "Mouse back"}, {ImGuiKey_None, "Mouse5", "Mouse forward"},
    {ImGuiKey_None, "WheelUp", "Wheel up"}, {ImGuiKey_None, "WheelDown", "Wheel down"},
};

std::string PressedKey() {
  for (int button = 0; button < 5; ++button) {
    if (ImGui::IsMouseClicked(button)) {
      return kMouse[button].name;
    }
  }
  if (@WHEEL@ && ImGui::GetIO().MouseWheel != 0.0f) {
    return ImGui::GetIO().MouseWheel > 0.0f ? "WheelUp" : "WheelDown";
  }
  for (const KeyName& key : kKeys) {
    if (ImGui::IsKeyPressed(key.key, false)) {
      return key.name;
    }
  }
  for (int i = 0; i < 26; ++i) {
    if (ImGui::IsKeyPressed(static_cast<ImGuiKey>(ImGuiKey_A + i), false)) {
      return std::string(1, static_cast<char>('A' + i));
    }
  }
  for (int i = 0; i < 10; ++i) {
    if (ImGui::IsKeyPressed(static_cast<ImGuiKey>(ImGuiKey_0 + i), false)) {
      return std::string(1, static_cast<char>('0' + i));
    }
    if (ImGui::IsKeyPressed(static_cast<ImGuiKey>(ImGuiKey_Keypad0 + i), false)) {
      return "Numpad" + std::string(1, static_cast<char>('0' + i));
    }
  }
  return {};
}

std::vector<std::string> SplitKeys(std::string_view text) {
  std::vector<std::string> keys;
  while (!text.empty()) {
    const size_t comma = text.find(',');
    if (comma != 0) {
      keys.emplace_back(text.substr(0, comma));
    }
    text = comma == std::string_view::npos ? std::string_view() : text.substr(comma + 1);
  }
  return keys;
}

std::string ShownKeys(std::string_view text) {
  std::string out;
  for (const std::string& key : SplitKeys(text)) {
    std::string shown = key;
    for (const auto& known : kKeys) {
      shown = key == known.name ? known.shown : shown;
    }
    for (const auto& known : kMouse) {
      shown = key == known.name ? known.shown : shown;
    }
    out += (out.empty() ? "" : " or ") + shown;
  }
  return out.empty() ? "No key" : out;
}

std::optional<double> Number(const std::string& text) {
  char* end = nullptr;
  const double value = std::strtod(text.c_str(), &end);
  return !text.empty() && *end == 0 ? std::optional(value) : std::nullopt;
}

bool Same(const std::string& a, const std::string& b) {
  const auto x = Number(a), y = Number(b);
  return a == b || (x && y && *x == *y);
}

class LauncherSettings final : public rex::SettingOwner {
 public:
  LauncherSettings() : SettingOwner("launcher") {}
  REX_SETTING(bool, mouse_invert, false, "Moving the mouse forward looks down");
  REX_SETTING(bool, pacing, true, "Show every frame for the same time");
  REX_SETTING(bool, adaptive_sync, false, "The monitor uses G-Sync or FreeSync");
  REX_SETTING(f64, frame_cap, 0.0, "Most frames per second, 0 for no cap", rex::Range{0.0, 1000.0});
  REX_SETTING(std::string, picture_shape, "auto", "The shape of the picture, W:H, or auto for the shape of the screen", rex::kRequiresRestart);
  REX_SETTING(bool, pc_input, true, "Keyboard and mouse as in the PC version");
  REX_SETTING(f64, pc_sensitivity, 5.0, "Mouse sensitivity of the PC version", rex::Range{0.01, 100.0});
  REX_SETTING(bool, pc_hints, true, "Keys instead of buttons in the game's messages");
@PC_KEYS@
  REX_SETTING(bool, pad_speaker, true, "Sounds from the speaker of a PS5 controller");
  REX_SETTING(f64, pad_volume, 0.8, "Volume of that speaker", rex::Range{0.0, 1.0});
  REX_SETTING(bool, pad_triggers, true, "The triggers of a PS5 controller push back");
  REX_SETTING(bool, pad_light, true, "The light of a PS5 controller shows the health");
  REX_SETTING(std::string, cheats, "", "The cheats and patches that are switched on");
};

LauncherSettings& Settings() {
  static LauncherSettings settings;
  return settings;
}

std::atomic<double> screen_rate{60.0};         // until the system says which screen the window is on
std::atomic<double> paced_target{0.0}, paced_average{0.0}, paced_slowest{0.0};

class Menu final : public rex::ui::DialogBase {
 public:
  explicit Menu(rex::ui::IUISystem& ui) : ui_(ui) {}

  bool WantsExclusiveInput() const override { return true; }     // the game must not react while the menu is open

  bool Draw(ImGuiIO& io) override {
    const float scale = std::clamp(io.DisplaySize.y / 1000.0f, 0.7f, 2.5f);
    Font(scale, 17.0f);
    Colors();
    ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(24 * scale, 20 * scale));
    ImGui::PushStyleVar(ImGuiStyleVar_FramePadding, ImVec2(10 * scale, 6 * scale));
    ImGui::PushStyleVar(ImGuiStyleVar_ItemSpacing, ImVec2(10 * scale, 7 * scale));
    ImGui::PushStyleVar(ImGuiStyleVar_FrameRounding, 5 * scale);
    ImGui::PushStyleVar(ImGuiStyleVar_WindowRounding, 9 * scale);
    ImGui::PushStyleVar(ImGuiStyleVar_ScrollbarSize, 12 * scale);
    ImGui::PushStyleVar(ImGuiStyleVar_GrabMinSize, 14 * scale);

    const ImVec2 size(std::min(io.DisplaySize.x * 0.94f, 980 * scale), io.DisplaySize.y * 0.82f);
    ImGui::SetNextWindowSize(size);
    ImGui::SetNextWindowPos(ImVec2(io.DisplaySize.x / 2, io.DisplaySize.y / 2), ImGuiCond_Always, ImVec2(0.5f, 0.5f));
    bool open = true;
    if (ImGui::Begin("Launcher menu", nullptr,
                     ImGuiWindowFlags_NoTitleBar | ImGuiWindowFlags_NoResize | ImGuiWindowFlags_NoMove |
                         ImGuiWindowFlags_NoCollapse | ImGuiWindowFlags_NoSavedSettings)) {
      Font(scale, 24.0f);
      ImGui::TextUnformatted(@NAME@);
      ImGui::PopFont();
      ImGui::SameLine(ImGui::GetContentRegionMax().x - 90 * scale);
      open = !ImGui::Button("Close", ImVec2(90 * scale, 0));
      if (ImGui::BeginTabBar("pages")) {
        for (const char* page : Pages()) {
          if (ImGui::BeginTabItem(page)) {
            ImGui::BeginChild("rows", ImVec2(0, -56 * scale));
            Page(page, scale);
            ImGui::EndChild();
            ImGui::EndTabItem();
          }
        }
        if (LauncherCheatCount() > 0 && ImGui::BeginTabItem("Cheats")) {
          LauncherCheatsShown();
          ImGui::BeginChild("cheats", ImVec2(0, -56 * scale));
          Cheats(scale);
          ImGui::EndChild();
          ImGui::EndTabItem();
        }
        ImGui::EndTabBar();
      }
      Footer(scale);
    }
    if (capturing_.empty() && ImGui::IsKeyPressed(ImGuiKey_Escape, false) && !released_) {
      open = false;
    }
    released_ = false;
    ImGui::End();
    ImGui::PopStyleVar(7);
    ImGui::PopStyleColor(colors_);
    ImGui::PopFont();
    if (!open) {
      capturing_.clear();
    }
    return open;
  }

 private:
  static void Font(float scale, float size) { ImGui::PushFont(font, size * scale); }

  void Colors() {
    const auto set = [this](ImGuiCol slot, unsigned rgb, float alpha = 1.0f) {
      ImGui::PushStyleColor(slot, ImVec4(((rgb >> 16) & 255) / 255.0f, ((rgb >> 8) & 255) / 255.0f, (rgb & 255) / 255.0f, alpha));
      ++colors_;
    };
    colors_ = 0;
    set(ImGuiCol_WindowBg, 0x17191D, 0.97f);
    set(ImGuiCol_ChildBg, 0x17191D, 0.0f);
    set(ImGuiCol_PopupBg, 0x22262C);
    set(ImGuiCol_Border, 0x3A3F48);
    set(ImGuiCol_Text, 0xE9E6DF);
    set(ImGuiCol_TextDisabled, 0xA09C93);
    set(ImGuiCol_FrameBg, 0x2A2E35);
    set(ImGuiCol_FrameBgHovered, 0x343942);
    set(ImGuiCol_FrameBgActive, 0x3A3F48);
    set(ImGuiCol_Button, 0x2A2E35);
    set(ImGuiCol_ButtonHovered, 0x343942);
    set(ImGuiCol_ButtonActive, 0x4A505B);
    set(ImGuiCol_CheckMark, 0xE8A13A);
    set(ImGuiCol_SliderGrab, 0xE8A13A);
    set(ImGuiCol_SliderGrabActive, 0xF4B454);
    set(ImGuiCol_Header, 0x3A3F48);
    set(ImGuiCol_HeaderHovered, 0x3A3F48);
    set(ImGuiCol_HeaderActive, 0x4A505B);
    set(ImGuiCol_Separator, 0x2A2E35);
    set(ImGuiCol_Tab, 0x17191D);
    set(ImGuiCol_TabHovered, 0x343942);
    set(ImGuiCol_TabSelected, 0x2A2E35);
    set(ImGuiCol_TabSelectedOverline, 0xE8A13A);
    set(ImGuiCol_ScrollbarBg, 0x17191D, 0.0f);
    set(ImGuiCol_ScrollbarGrab, 0x3A3F48);
  }

  static rex::SettingBase* Find(const char* name) {
    const auto found = REX_SETTINGS().Find(name);
    return found ? *found : nullptr;
  }

  void Write(const char* name, const std::string& text) {
    if (const auto status = REX_SETTINGS().SetText(name, text); !status) {
      problem_ = status.error().message;
    } else {
      problem_.clear();
      changed_ = true;
    }
  }

  // Keeps every change, so nothing is lost when the game closes or crashes.
  void Save() {
    if (changed_ && !ImGui::IsAnyItemActive()) {
      changed_ = false;
      if (const auto status = rex::app::SaveSettings(); !status) {
        problem_ = status.error().message;
      }
    }
  }

  void Page(const char* page, float scale) {
    if (std::string_view(page) == "Detail") {
      ImGui::TextUnformatted("Quality preset");
      for (const Preset& preset : Presets()) {
        ImGui::SameLine();
        if (ImGui::Button(preset.label)) {
          for (const auto& [name, value] : preset.values) {
            Write(name, value);
          }
        }
      }
      ImGui::Separator();
    }
    if (std::string_view(page) == "Frame rate" && paced_target > 0.0) {
      ImGui::Text("Now holding %.0f fps", paced_target.load());
      ImGui::SameLine();
      ImGui::TextDisabled("average %.0f, slowest 1%% %.0f", paced_average.load(), paced_slowest.load());
      ImGui::Separator();
    }
    for (const Row& row : Rows()) {
      if (std::string_view(row.page) == page) {
        Option(row, scale);
      }
    }
    if (std::string_view(page) == "Controls") {
      if (const std::string state = LauncherPadState(); !state.empty()) {
        ImGui::AlignTextToFramePadding();
        ImGui::Text("PS5 controller: %s", state.c_str());
        ImGui::SameLine(ImGui::GetContentRegionMax().x - 306 * scale);
        if (ImGui::Button("Test the speaker", ImVec2(300 * scale, 0))) {
          LauncherPadTest();
        }
        ImGui::Separator();
      }
      Keys(scale);
    }
  }

  void Cheats(float scale) {
    std::string_view group;
    const float width = 300 * scale;
    const float right = ImGui::GetContentRegionMax().x - width - 6 * scale;
    for (int i = 0; i < LauncherCheatCount(); ++i) {
      LauncherCheat& cheat = LauncherCheatAt(i);
      if (group != cheat.group) {
        ImGui::Dummy(ImVec2(0, group.empty() ? 0 : 8 * scale));
        group = cheat.group;
        ImGui::TextColored(ImVec4(0.91f, 0.63f, 0.23f, 1), "%s", cheat.group);
        ImGui::Separator();
      }
      const int state = cheat.state;
      ImGui::PushID(i);
      ImGui::BeginDisabled(state != 1);
      ImGui::BeginGroup();
      ImGui::AlignTextToFramePadding();
      ImGui::TextUnformatted(cheat.label);
      if (state != 1) {
        ImGui::SameLine();
        ImGui::TextDisabled("%s", state < 0 ? "Not found in this game" : "Looking for it");
      }
      if (*cheat.help) {
        Font(scale, 14.0f);
        ImGui::PushStyleColor(ImGuiCol_Text, ImGui::GetStyleColorVec4(ImGuiCol_TextDisabled));
        ImGui::PushTextWrapPos(right - 20 * scale);
        ImGui::TextUnformatted(cheat.help);
        ImGui::PopTextWrapPos();
        ImGui::PopStyleColor();
        ImGui::PopFont();
      }
      ImGui::EndGroup();
      ImGui::SameLine(right);
      ImGui::SetNextItemWidth(width);
      float value = cheat.value;
      bool on = value != cheat.normal;
      if (cheat.kind == 2) {
        if (ImGui::Button(std::string_view(cheat.id).starts_with("go_") ? "Load" : "Do it", ImVec2(120 * scale, 0))) {
          LauncherCheatSet(i, 1.0f);
        }
      } else if (cheat.kind == 0 ? ImGui::Checkbox("##cheat", &on)
                                 : ImGui::SliderFloat("##cheat", &value, cheat.low, cheat.high,
                                                      (std::string(cheat.high > 20.0f ? "%.0f" : "%.2f") + cheat.unit).c_str(),
                                                      ImGuiSliderFlags_AlwaysClamp)) {
        LauncherCheatSet(i, cheat.kind == 0 ? (on ? 1.0f : 0.0f) : value);
        Write("launcher.cheats", LauncherCheatText());
      }
      ImGui::EndDisabled();
      ImGui::Separator();
      ImGui::PopID();
    }
  }

  void Option(const Row& row, float scale) {
    std::vector<rex::SettingBase*> settings;
    for (const char* name : row.names) {
      if (rex::SettingBase* setting = Find(name)) {
        settings.push_back(setting);
      }
    }
    if (settings.size() != row.names.size()) {
      return;
    }
    const bool frozen = std::ranges::any_of(settings, [](const auto* s) { return s->IsFrozen(); });
    const bool restart = std::ranges::any_of(
        settings, [](const auto* s) { return s->GetConstraints().mode == rex::SettingMode::kRequiresRestart; });
    const float width = 300 * scale;
    const float right = ImGui::GetContentRegionMax().x - width - 6 * scale;
    ImGui::PushID(row.label);
    ImGui::BeginGroup();
    ImGui::AlignTextToFramePadding();
    ImGui::TextUnformatted(row.label);
    if (frozen || restart) {
      ImGui::SameLine();
      Font(scale, 14.0f);
      ImGui::TextColored(ImVec4(0.91f, 0.63f, 0.23f, 1), "%s", frozen ? "Change this in the launcher" : "After a restart");
      ImGui::PopFont();
    }
    if (*row.help) {
      Font(scale, 14.0f);
      ImGui::PushStyleColor(ImGuiCol_Text, ImGui::GetStyleColorVec4(ImGuiCol_TextDisabled));
      ImGui::PushTextWrapPos(right - 20 * scale);
      ImGui::TextUnformatted(row.help);
      ImGui::PopTextWrapPos();
      ImGui::PopStyleColor();
      ImGui::PopFont();
    }
    ImGui::EndGroup();
    ImGui::SameLine(right);
    ImGui::SetNextItemWidth(width);
    ImGui::BeginDisabled(frozen);
    Control(row, settings);
    ImGui::EndDisabled();
    ImGui::Separator();
    ImGui::PopID();
  }

  void Control(const Row& row, const std::vector<rex::SettingBase*>& settings) {
    const std::string current = settings.front()->GetText();
    if (row.kind == Kind::kToggle) {
      bool on = current == "true";
      if (ImGui::Checkbox("##value", &on)) {
        for (const char* name : row.names) {
          Write(name, on ? "true" : "false");
        }
      }
      return;
    }
    if (row.kind == Kind::kSlider) {
      const float factor = row.percent ? 100.0f : 1.0f;
      float value = static_cast<float>(Number(current).value_or(row.low)) * factor;
      if (ImGui::SliderFloat("##value", &value, row.low * factor, row.high * factor, (row.percent ? "%.0f%%" : std::string("%.2f") + row.unit).c_str(),
                             ImGuiSliderFlags_AlwaysClamp)) {
        for (const char* name : row.names) {
          Write(name, std::to_string(value / factor));
        }
      }
      return;
    }
    const auto chosen = std::ranges::find_if(row.choices, [&](const Choice& choice) {
      for (size_t i = 0; i < settings.size(); ++i) {
        if (!Same(settings[i]->GetText(), choice.values[i])) {
          return false;
        }
      }
      return true;
    });
    if (ImGui::BeginCombo("##value", chosen == row.choices.end() ? "Custom" : chosen->label, ImGuiComboFlags_HeightLarge)) {
      for (auto choice = row.choices.begin(); choice != row.choices.end(); ++choice) {
        if (ImGui::Selectable(choice->label, choice == chosen)) {
          for (size_t i = 0; i < row.names.size(); ++i) {
            Write(row.names[i], choice->values[i]);
          }
        }
      }
      ImGui::EndCombo();
    }
  }

  void Keys(float scale) {
    ImGui::Dummy(ImVec2(0, 8 * scale));
    ImGui::AlignTextToFramePadding();
    ImGui::TextUnformatted("Keys");
    ImGui::SameLine();
    ImGui::TextDisabled("Click a button, then press the new key or mouse button.");
    const float width = 300 * scale;
    const float right = ImGui::GetContentRegionMax().x - width - 6 * scale;
    ImGui::SameLine(ImGui::GetContentRegionMax().x - 126 * scale);
    if (ImGui::Button("Reset keys", ImVec2(120 * scale, 0))) {
      for (const Bind& bind : Binds()) {
        Write(bind.name, bind.keys);
      }
    }
    ImGui::Separator();
    if (!capturing_.empty()) {
      if (const std::string key = armed_ ? PressedKey() : std::string(); !key.empty()) {
        Assign(capturing_, key);
        capturing_.clear();
        released_ = true;                      // Escape was the new key, so it does not close the menu
      }
      armed_ = true;
    }
    const bool waiting = !capturing_.empty() || released_;
    for (const Bind& bind : Binds()) {
      const rex::SettingBase* setting = Find(bind.name);
      if (!setting) {
        continue;
      }
      ImGui::PushID(bind.name);
      ImGui::AlignTextToFramePadding();
      ImGui::TextUnformatted(bind.use);
      ImGui::SameLine(right * 0.55f);
      ImGui::TextDisabled("%s", bind.button);
      ImGui::SameLine(right);
      const bool mine = capturing_ == bind.name;
      const std::string text = mine ? "Press a key or mouse button" : ShownKeys(setting->GetText());
      ImGui::BeginDisabled(waiting && !mine);
      if (ImGui::Button((text + "##key").c_str(), ImVec2(width, 0)) && !waiting) {
        capturing_ = bind.name;
        armed_ = false;
      }
      ImGui::EndDisabled();
      ImGui::PopID();
    }
  }

  // Gives a button one key, and takes that key away from any other button.
  void Assign(const std::string& name, const std::string& key) {
    for (const Bind& bind : Binds()) {
      const rex::SettingBase* setting = Find(bind.name);
      if (!setting || name == bind.name) {
        continue;
      }
      std::vector<std::string> keys = SplitKeys(setting->GetText());
      if (std::erase(keys, key)) {
        std::string text;
        for (const std::string& left : keys) {
          text += (text.empty() ? "" : ",") + left;
        }
        Write(bind.name, text);
      }
    }
    Write(name.c_str(), key);
  }

  void Footer(float scale) {
    Save();
    ImGui::Separator();
    if (ImGui::Button("Frame rate and statistics")) {
      ui_.ToggleOverlay("debug");
    }
    ImGui::SameLine();
    if (ImGui::Button("All settings")) {
      ui_.ToggleOverlay("settings");
    }
    ImGui::SameLine();
    if (!problem_.empty()) {
      ImGui::TextColored(ImVec4(1.0f, 0.7f, 0.63f, 1), "%s", problem_.c_str());
    } else if (!REX_SETTINGS().GetRestartPending().empty()) {
      ImGui::TextColored(ImVec4(0.91f, 0.63f, 0.23f, 1), "Saved. Some changes start after you restart the game.");
    } else {
      ImGui::TextDisabled("Changes are saved right away.");
    }
    ImGui::SameLine(ImGui::GetContentRegionMax().x - 130 * scale);
    if (ImGui::Button(quitting_ ? "Quit now?" : "Quit game", ImVec2(130 * scale, 0))) {
      if (quitting_) {
        rex::app::RequestShutdown(0);
      }
      quitting_ = true;
    } else if (quitting_ && ImGui::IsMouseClicked(0) && !ImGui::IsItemHovered()) {
      quitting_ = false;
    }
  }

 public:
  static inline ImFont* font = nullptr;        // null is the SDK's own small font

 private:
  rex::ui::IUISystem& ui_;
  std::string capturing_;                      // the button that waits for its new key
  std::string problem_;
  bool armed_ = false;
  bool released_ = false;
  bool changed_ = false;
  bool quitting_ = false;
  int colors_ = 0;
};

std::unique_ptr<rex::ui::IDialog> MakeMenu(rex::ui::IUISystem& ui) {
  return std::make_unique<Menu>(ui);
}

constexpr rex::ui::OverlayConfig kOverlays[] = {{"menu", {rex::VirtualKey::kF1}, MakeMenu}};

}  // namespace

bool LauncherInvertsMouse() {
  return Settings().mouse_invert.Get();
}

bool LauncherPcInput() {
  return Settings().pc_input.Get();
}

bool LauncherPcHints() {
  return Settings().pc_hints.Get();
}

double LauncherPcSensitivity() {
  return Settings().pc_sensitivity.Get();
}

@PC_GETTERS@
std::string LauncherKeyShown(const std::string& key) {
  return ShownKeys(key);
}

static std::atomic<double> shown_shape{16.0 / 9.0};

double LauncherShownShape() {
  const auto found = REX_SETTINGS().Find("gpu.xenos.present_letterbox");
  return found && *found && (*found)->GetText() == "false" ? 0.0 : shown_shape.load();
}

// The shape the game shall draw in, and the runtime shall show. `own` is the one of the TV it asked for.
double LauncherPictureShape(double own) {
  double width = 0.0, height = 0.0;
  const std::string text = Settings().picture_shape.Get();
  if (const size_t colon = text.find(':'); colon != std::string::npos) {
    width = std::strtod(text.c_str(), nullptr);
    height = std::strtod(text.c_str() + colon + 1, nullptr);
  } else if (rex::ui::IUISystem* ui = REX_UI()) {
    if (const auto native = ui->GetNativeWindow(); native && native->sdl) {
      auto* const window = static_cast<SDL_Window*>(native->sdl);
      int w = 0, h = 0;
      const SDL_DisplayMode* const mode = ui->GetSettings().fullscreen.Get() ? SDL_GetCurrentDisplayMode(SDL_GetDisplayForWindow(window)) : nullptr;
      if (mode) {
        w = mode->w;
        h = mode->h;
      } else {
        SDL_GetWindowSizeInPixels(window, &w, &h);
      }
      width = w;
      height = h;
    }
  }
  double shape = height > 0.0 ? width / height : own;
  if (!(shape > own + 0.01 && shape <= 4.0)) {
    shape = own;                               // a narrower screen gets bars, because the game would show less of the sides
  }
  const std::string shown = shape == own ? "" : std::to_string(std::lround(shape * 1000.0)) + ":1000";
  if (const auto status = REX_SETTINGS().SetText("gpu.xenos.present_aspect", shown); !status) {
    LauncherNote("Launcher picture: the runtime cannot show another shape: " + status.error().message);
    return own;
  }
  shown_shape = shape;
  LauncherNote("Launcher picture: " + std::to_string(shape) + " to 1" + (shape == own ? ", as on the console" : ""));
  return shape;
}

bool LauncherPadSpeaker() {
  return Settings().pad_speaker.Get();
}

bool LauncherPadTriggers() {
  return Settings().pad_triggers.Get();
}

bool LauncherPadLight() {
  return Settings().pad_light.Get();
}

double LauncherPadVolume() {
  return Settings().pad_volume.Get();
}

bool LauncherPacing() {
  return Settings().pacing.Get();
}

bool LauncherAdaptiveSync() {
  return Settings().adaptive_sync.Get();
}

double LauncherFrameCap() {
  return Settings().frame_cap.Get();
}

double LauncherDefaultScreenRate() {
  return screen_rate;
}

void LauncherPacingResult(double target, double average, double slowest) {
  paced_target = target;
  paced_average = average;
  paced_slowest = slowest;
}

rex::Result<void> LauncherAddSettings(rex::SettingsRegistry& settings) {
  return settings.Register(Settings());
}

// Pages that hold code or constants cannot be written until this allows it.
bool LauncherUnprotect(uint32_t address, uint32_t size) {
  auto* const runtime = REX_RUNTIME();
  auto* const memory = runtime ? dynamic_cast<rex::kernel::GuestAddressSpace*>(&runtime->GetGuestHeap()) : nullptr;
  auto* const heap = memory ? memory->LookupHeap(address) : nullptr;
  if (!heap) {
    return false;
  }
  constexpr uint32_t kWanted = rex::kernel::kMemoryProtectRead | rex::kernel::kMemoryProtectWrite;
  for (const uint32_t at : {address, address + size - 1}) {
    uint32_t now = 0;
    if (!heap->QueryProtect(at, &now) || ((now & kWanted) != kWanted && !heap->Protect(at & ~0xFFFu, 0x1000, kWanted))) {
      return false;
    }
  }
  return true;
}

void LauncherNote(const std::string& text) {
  REXLOG_INFO("{}", text);
}

namespace {

// Every game carries a small picture of itself, which the console shows. It is a PNG in a table of the program's data.
std::vector<unsigned char> TitlePicture(const uint8_t* memory) {
  const auto word = [memory](uint32_t at) {
    return uint32_t{memory[at]} << 24 | uint32_t{memory[at + 1]} << 16 | uint32_t{memory[at + 2]} << 8 | memory[at + 3];
  };
  constexpr uint32_t kFrom = static_cast<uint32_t>(REX_IMAGE_BASE), kTo = kFrom + static_cast<uint32_t>(REX_IMAGE_SIZE);
  constexpr uint32_t kHeader = 24, kEntry = 18, kFree = 8, kPictures = 2, kTitle = 0x8000;
  for (uint32_t at = kFrom; at + kHeader < kTo; at += 16) {
    if (word(at) != 0x58444246u || word(at + 4) != 0x10000u) {      // "XDBF"
      continue;
    }
    const uint32_t entries = word(at + 8), used = word(at + 12), free = word(at + 16);
    if (entries > 4096 || free > 4096 || used > entries || kTo - at < kHeader + entries * kEntry + free * kFree) {
      continue;
    }
    const uint32_t data = at + kHeader + entries * kEntry + free * kFree;
    for (uint32_t i = 0; i < used; ++i) {
      const uint32_t entry = at + kHeader + i * kEntry;
      const uint32_t offset = word(entry + 10), size = word(entry + 14);
      if ((word(entry) >> 16) != kPictures || word(entry + 2) != 0 || word(entry + 6) != kTitle || size < 64 || size > 1u << 20 ||
          offset > kTo - data || size > kTo - data - offset || word(data + offset) != 0x89504E47u) {
        continue;
      }
      return {memory + data + offset, memory + data + offset + size};
    }
  }
  return {};
}

void ShowPicture(const uint8_t* memory) {
  const std::vector<unsigned char> picture = TitlePicture(memory);
  if (picture.empty()) {
    return;
  }
  if (const rex::ui::IUISystem* ui = REX_UI()) {
    if (const auto window = ui->GetNativeWindow()) {
      LauncherWindowPicture(window->window, picture.data(), static_cast<unsigned>(picture.size()));
    }
  }
  // The launcher shows it too. It passes a place to keep it.
  const char* const place = std::getenv("XENO360_PICTURE");
  if (place && *place) {
    const std::filesystem::path path(std::u8string(reinterpret_cast<const char8_t*>(place)));
    std::error_code error;
    if (!std::filesystem::exists(path, error)) {
      std::ofstream(path, std::ios::binary).write(reinterpret_cast<const char*>(picture.data()),
                                                  static_cast<std::streamsize>(picture.size()));
    }
  }
}

}  // namespace

bool LauncherPreloading() {
  static const char* const place = std::getenv("XENO360_PRELOAD");
  return place && *place;
}

namespace {

// Plays the start of a game that nobody has made a list of levels for. It presses what gets through logos, menus and
// questions, and then walks and looks around. The launcher maps these keys to the buttons for as long as it preloads.
void PressButtons(rex::ui::IUISystem& ui) {
  using namespace std::chrono_literals;
  const auto key = [&ui](char which, bool down) {
    ui.PostTask([which, down] {
      if (rex::hid::IInputSystem* const input = REX_INPUT()) {
        rex::InputEvent event;
        event.type = rex::InputEvent::Type::kFocusGained;              // the hidden window never has it, and keys would not count
        input->OnInputEvent(event);
        event = {};
        event.type = down ? rex::InputEvent::Type::kKeyDown : rex::InputEvent::Type::kKeyUp;
        event.key = static_cast<rex::VirtualKey>(which);
        input->OnInputEvent(event);
      }
    });
  };
  const auto press = [&key](char which, std::chrono::milliseconds held = 130ms, std::chrono::milliseconds after = 1300ms) {
    key(which, true);
    std::this_thread::sleep_for(held);
    key(which, false);
    std::this_thread::sleep_for(after);
  };
  std::this_thread::sleep_for(6s);
  for (int i = 0; i < 28; ++i) {               // Start skips logos and leaves the title screen. A always comes after it, which continues a paused game
    press(@START@);
    press(@A@);
  }
  for (int round = 0;; ++round) {
    press(@A@);
    press(@A@);
    press(round % 2 ? @RIGHT@ : @DOWN@, 130ms, 400ms);                // a question where the first answer is no
    press(@A@);
    press(@LOOK@, 1500ms, 100ms);
    press(@WALK@, 3000ms, 100ms);
    press(@FIRE@, 400ms, 300ms);
    press(@LOOK@, 1500ms, 100ms);
    press(@WALK@, 3000ms, 100ms);
    press(@USE@, 600ms, 300ms);
  }
}

void Preload(rex::ui::IUISystem& ui) {
  if (const auto window = ui.GetNativeWindow()) {
    LauncherHideWindow(window->window);
  }
  // The launcher ends the program. This is for when the launcher itself is gone.
  std::thread([] {
    std::this_thread::sleep_for(std::chrono::minutes(LauncherTourRuns() ? 45 : 15));
    std::_Exit(0);
  }).detach();
  if (!LauncherTourRuns()) {
    std::thread([&ui] { PressButtons(ui); }).detach();
  }
}

}  // namespace

bool LauncherChecking() {
  static const char* const place = std::getenv("XENO360_CHECK");
  return place && *place;
}

// Lists the places in the code that the game's data or code points at and that look like functions, then ends the program.
// Runs for the launcher right after a recompile, which compares them with the functions it has. The game does not start.
[[noreturn]] void LauncherCheck(const uint8_t* memory) {
  const auto word = [memory](uint32_t at) {
    return uint32_t{memory[at]} << 24 | uint32_t{memory[at + 1]} << 16 | uint32_t{memory[at + 2]} << 8 | memory[at + 3];
  };
  constexpr uint32_t kFrom = static_cast<uint32_t>(REX_IMAGE_BASE), kTo = kFrom + static_cast<uint32_t>(REX_IMAGE_SIZE);
  constexpr uint32_t kCode = static_cast<uint32_t>(REX_CODE_BASE), kEnd = kCode + static_cast<uint32_t>(REX_CODE_SIZE);
  std::set<uint32_t> found;
  // Data also points at the inside of functions, for errors and table jumps. A function starts by saving its return
  // address before it calls another one, and does not touch the registers of its caller without saving them.
  const auto starts = [&](uint32_t at) {
    for (uint32_t i = 0; i < 12 && at + 4 * i < kEnd; ++i) {
      const uint32_t code = word(at + 4 * i), op = code >> 26, to = code >> 21 & 31, from = code >> 16 & 31;
      if ((code & 0xFC1FFFFFu) == 0x7C0802A6u) {                                  // mflr
        return true;
      }
      if (code == 0x4E800020u || code == 0x4E800420u || (op == 18 && !(code & 1))) {
        return i > 0 || op != 18;
      }
      const bool store = (op >= 36 && op <= 39) || op == 44 || op == 45 || op == 47 || op == 62;
      const bool load = (op >= 32 && op <= 35) || (op >= 40 && op <= 43) || op == 46 || op == 58;
      const bool both = store || load || op == 7 || op == 8 || op == 14 || op == 15 || (op >= 20 && op <= 31);
      if (op == 0 || op == 1 || code == 0xFFFFFFFFu || (op == 18 && (code & 1)) || (load && from == 1) ||
          (store && from != 1 && to >= 14) || (both && !store && to >= 14) || ((both || op == 10 || op == 11 || (op >= 48 && op <= 55)) && from >= 14)) {
        return false;
      }
    }
    return true;
  };
  // It also is behind the end of another one, or behind the filling between them.
  const auto look = [&](uint32_t at) {
    if (at % 4 || at < kCode + 4 || at >= kEnd || found.contains(at)) {
      return;
    }
    const uint32_t before = word(at - 4);
    const bool ended = before == 0 || before == 0x4E800020u || before == 0x4E800420u || (before >> 26 == 18 && !(before & 1));
    if (ended && starts(at)) {
      found.insert(at);
    }
  };
  for (uint32_t at = kFrom; at + 4 <= kTo; at += 4) {
    if (at < kCode || at >= kEnd) {
      look(word(at));
    }
  }
  uint32_t high[32] = {}, set[32] = {};                    // lis, then addi or ori, makes the address of a function
  for (uint32_t at = kCode; at < kEnd; at += 4) {
    const uint32_t code = word(at), op = code >> 26, to = code >> 21 & 31, from = code >> 16 & 31, low = code & 0xFFFFu;
    if (op == 15 && from == 0) {
      high[to] = low << 16;
      set[to] = at;
    } else if (op == 14 && from != 0 && set[from] && at - set[from] <= 64) {
      look(high[from] + static_cast<uint32_t>(static_cast<int16_t>(low)));
    } else if (op == 24 && set[to] && at - set[to] <= 64) {
      look(high[to] | low);
    }
  }
  std::ofstream out(std::filesystem::path(std::u8string(reinterpret_cast<const char8_t*>(std::getenv("XENO360_CHECK")))));
  for (const uint32_t at : found) {
    out << std::hex << at << "\n";
  }
  out.close();
  std::_Exit(0);
}

void LauncherStartCheats(rex::kernel::TitleRuntime& title) {
  uint8_t* const memory = title.GetMembase().GetBase();
  if (LauncherChecking()) {
    LauncherCheck(memory);
  }
  ShowPicture(memory);
  LauncherCheatRead(Settings().cheats.Get());
  LauncherCheatsLaunch(memory);
}

void LauncherAddMenu(rex::ui::IUISystem& ui) {
  if (const auto displays = ui.GetDisplays(); !displays.empty() && displays.front().refresh_rate > 1.0f) {
    screen_rate = displays.front().refresh_rate;
  }
  if (LauncherPreloading()) {
    Preload(ui);
    return;
  }
  if (!ui.HasWindow() || !ui.AddOverlays(kOverlays)) {
    return;
  }
  for (const char* path : {"C:\\Windows\\Fonts\\segoeui.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"}) {
    std::error_code error;
    if (std::filesystem::exists(path, error)) {
      Menu::font = ui.GetFonts().AddFontFromFileTTF(path, 17.0f);
      if (Menu::font) {
        break;
      }
    }
  }
}
"""
