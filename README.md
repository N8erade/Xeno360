# Xeno360

Turns an Xbox 360 game you ripped yourself into a native PC program, then runs it with your choice of
resolution, frame rate and detail. It is a front end for the open source
[ReXGlue SDK](https://github.com/rexglue/rexglue-sdk), which translates the PowerPC code to C++. Clang then
compiles that C++ for your PC.

No game, game file or game code is included here. You need your own copy of the game, ripped from your own disc.
Xeno360 is an independent project and is not affiliated with Microsoft or any game's publisher.

**[Download the newest Xeno360.exe](https://github.com/N8erade/Xeno360/releases/latest)** (Windows)

## Expect some games not to work

ReXGlue is early software, and its authors say it is not a one-click way to run every game. A finished
recompile means the code was translated. It does not mean the game will boot, look right or be playable.
Many games need fixes written for that one game.

## Install

You need a 64-bit Intel or AMD PC and an internet connection. Allow about 40 GB of free space for the tools and
one large game.

**Windows:** put `Xeno360.exe` in a folder of its own, such as `C:\Xeno360`, and open it. It is portable. The
first start unpacks the launcher, its Python, the ReXGlue SDK, Clang, CMake and Ninja into one folder beside it:

```
Xeno360.exe
Xeno360 Data\
    games\          one folder for each game: the PC program, settings, saves, DLC and updates
    shader-cache\   saved shaders
    app\  sdk\  tools\
```

Nothing is written to the registry, the start menu, the desktop or AppData. To move the launcher, close it and move the
.exe and `Xeno360 Data` together. Disc images you keep in the same folder are found again after the move, also under
another drive letter. To remove everything, delete both. Do not use a OneDrive folder: it would upload gigabytes.

**Updates.** At each start, Xeno360 looks for a newer release on this page. It downloads the new .exe, compares it with the
checksum that GitHub publishes, and puts it in the place of the old one. Your games, saves and settings stay. It opens the
new version at the next start, or right away with **Restart now**. The Setup page has a switch for this. With it off,
Xeno360 only tells you that there is a newer version. It sends nothing about you or your games.

If you used the old Recomp Launcher, which
kept its files in AppData, Xeno360 offers to move your games over and removes what the old one left.

One tool cannot be inside the file: Visual Studio's C++ tools, which only Microsoft may distribute. Only recompiling
needs them. Playing a finished game does not. If they are missing, the Setup page opens by itself, and **Install everything
missing** gets them from Microsoft and shows the progress. Windows asks for permission.

The file is not signed with a paid certificate, so Windows may show "Windows protected your PC" the first time. Choose
More info, then Run anyway.

**Windows, from the source folder:** double-click `install-windows.bat`, then use `start-windows.bat`. To build the exe,
see `packaging/build_windows_exe.py`.

**Linux** (Ubuntu 24.04 or newer): run `./install-linux.sh`, then `./start-linux.sh`.

Then add your disc image, package file or extracted folder, press **Recompile**, and then **Play**. The Setup page
in the launcher shows what is installed and can install anything missing.

The library shows every game as a card with its next step. **Settings** starts with the choices most people need, and
**Show every setting** opens the rest. More > Choose a cover picture replaces the drawn cover.

## Compatibility

The Compatibility page lists which games work, best first, from three sources:

- **Played in Xeno360.** Results of this project and of other players. Answer **How does it run?** on a game's page to rate
  it for yourself. **Share it** opens a filled-in report on this project's issues page. Nothing is sent until you press
  the button there. Every launcher reads these reports, so the list grows as people test games.
- **On this PC.** Your own answer always comes first.
- **PC versions.** Projects that made a PC version of one single game with the same method. Their fixes are usually not in
  Xeno360, so it is a sign that the game can work, not a promise. They come from
  [recompiled-games-list](https://github.com/wangxiaoxiang5599/recompiled-games-list) (CC BY 4.0), shortened.

## Cheats

The **Cheats** tab has switches for the selected game, and the F1 menu has the same page, where they work at once. A game
that was recompiled before they existed needs one more recompile. Until then it plays as before.

- **World at War and Modern Warfare 3** have cheats made for Xeno360: god mode, endless ammo and sprint, enemies that
  ignore you, no fall damage, game speed, running speed, jump height, gravity, knife reach, field of view and third
  person. World at War also has flying through walls, endless Zombies points, and buttons that refill ammo and give
  every weapon. They work with the USA/Europe discs. The launcher finds the game's settings by name while it runs, and
  a cheat it cannot find is marked **Not found in this game**.
- **More than 400 other discs** have community patches from
  [xenia-canary/game-patches](https://github.com/xenia-canary/game-patches): cheats, higher frame rates and picture changes.
  They were made for an emulator that changes the game's instructions. Xeno360 downloads the file for your exact disc
  when you ask for it, and translates each patch into a switch. One that needs new code of its own is left out, and
  the tab says why. Nobody has tested them with recompiled games.

Cheats can break scripted scenes. Keep a save from before. Everything here is for playing alone on your own PC.

## Settings worth knowing

- **Render resolution** multiplies what the game draws, so 3× is 4K for a 720p game. With
  Vulkan, some graphics drivers cannot go above 2×. Direct3D 12 on Windows lowers the scale by itself.
- **Game refresh rate** is what can raise the frame rate. Some games run too fast with it. World at War and Modern
  Warfare 3 do not need it: see below.
- **Frame rate cap** only lowers the frame rate.
- **Detail** covers filtering, anti-aliasing, texture memory and accuracy. Draw distance, shadow quality and
  models are part of the game itself, so changing them takes a patch for that game.

## Smooth frame rate

**Even pacing.** World at War and Modern Warfare 3 wait for the TV's next refresh before they show a frame, so on a fast
screen a frame that is slightly late takes twice as long as the last one. That is stutter, even at a high average.
**Smooth frame pacing** under Frame rate, on by default, shows every frame for the same time instead. If your PC
cannot hold the full rate, the game settles on the next lower one it can hold and tries again later. Without G-Sync or
FreeSync that is an even fraction of your refresh rate, such as 165, 82 or 55. With it, turn on **My monitor has G-Sync
or FreeSync**, and the game can choose from many more. The F1 menu shows the rate it holds, and the game log has a line
about it every 15 seconds or so.

**Saved shaders.** The first time a game shows something new, its shader has to be compiled, which can cause a short
hitch or make an object appear late. Each one is saved and prepared at the next start, so that place is smooth from then
on. The start takes a few seconds longer as the number grows. They are kept in `shader-cache` in the data folder, and
stay there when you remove a game, add it again or recompile it. **Show every setting** has them under Detail, with their number.

If it still stutters: lower the render resolution one step, and keep the disc image on an SSD outside OneDrive or another
folder that is being synchronized. After moving it, use More > Game files have moved.

## The menu in the game

Press **F1** while you play. The menu has the same Display, Frame rate, Detail, Sound and Controls options as the
launcher, including every key. Changes are saved right away. Options marked "After a restart" start the next time you
open the game, and the few marked "Change this in the launcher" cannot change while a game runs. You can pick another
key on the Controls tab. **F3** shows the frame rate, and **F4** opens every setting the SDK has.

A game you recompiled with an older launcher needs one more recompile to get this menu.

## Keyboard and mouse

Turn on **Play with keyboard and mouse** on the Controls tab. Every button of the controller has a key there that you
can change. A controller keeps working at the same time.

In Call of Duty games of that generation, the launcher looks for the function that turns the view and adds the mouse to
it directly, so the view turns exactly as far as you move the mouse. It has been found in World at War and Modern Warfare 3.
In vehicles and on some mounted guns the game may only listen to the stick: set **Mouse aiming** to **Right stick** there.
In every other game the mouse always acts as the right stick. The games still show controller buttons on screen.

## Updates and DLC

On the **Updates and DLC** tab, add the files you copied from your own console, or a whole folder such as `Content` from
a USB drive. You can also drop them on the window. The launcher keeps the ones made for the selected game.

- **DLC** is unpacked into the game's saves folder and needs no recompile. Its license is taken from the file as it is.
- **A title update** changes the game's code, so the game has to be recompiled after adding or removing one. It has to
  match the edition of your disc (its media ID). Fixes that the launcher knows by position stop applying then, except
  those it can find again: for World at War that is both the audio fix and the Nazi Zombies switches.
- A mod inside a disc image may stop working with a title update, because mods are made for one version.

## What the launcher repairs by itself

- **Script error recovery and table jumps.** After translating a game, the launcher looks for two patterns that the
  recompiler gets wrong in many games, fixes them, and translates again.
- **Missed functions.** If a game stops because it called a function the recompiler had missed, the launcher adds it
  and asks you to recompile. Some games need this several times.
- **Memory limit.** If a game closes because it ran out of memory, the launcher removes the limit. Press Play again.

## Games with extra fixes

- **Modern Warfare 3** (USA/Europe disc): campaign and Special Ops.
- **World at War** (USA/Europe disc): campaign and Nazi Zombies. The Cheats tab can unlock Nazi Zombies without
  the campaign, or start the game straight in it.
- **Gears of War 3** (disc version 0.0.0.11): missed functions, 30 fps unlock and effect switches on the Cheats
  tab. Not confirmed on this launcher yet. The function list comes from
  [gears-of-war-3-recomp](https://github.com/Flippage/gears-of-war-3-recomp) by Flippage and contributors, which is
  also a complete PC version of its own.

Multiplayer is a separate program on both Call of Duty discs, which the launcher does not build yet. The names of the
engine's parts in the cheats follow [codxe](https://github.com/Lierrmm/codxe) (MIT).

## When a recompile or game fails

- **"The title has exited".** The game closed itself. Set **Game memory limit** to **No limit** under Detail, after **Show every setting**.
- **Analysis errors.** The launcher adds functions the analysis missed and tries again. If errors remain, add
  entries to `custom.toml` in the project folder (More > Open project folder). The
  [SDK guide](https://docs.rexglue.com) explains the format.
- **Out of memory.** Lower **Compile jobs** on the Log tab.
- **Crashes, or missing effects.** Try the other Graphics API, then **Effects the game reads back: Full**, then
  **Shader accuracy: Exact**. More > Show last game log has the reason for a crash.

## Your files

Game files are only read. Everything the launcher makes is in `Xeno360 Data` beside the .exe. When
it runs from the source folder, that is `%LOCALAPPDATA%\Recomp` on Windows or `~/.local/share/recomp-launcher` on Linux. The recompiled program contains the game's code, so keep it to
yourself, as you would the disc image.

## Tests

`python -m unittest discover tests` uses a small original PowerPC program, not a game.
`tests\test_windows_installer.ps1` checks the Windows installer without installing anything. `packaging/make_data.py` renews
the lists of community patches and PC versions.

## Making a release

Raise `VERSION` in `launcher/__init__.py`, build the .exe, then publish a release tagged `v` and that version, with the
file attached as `Xeno360.exe`. Every launcher finds it at its next start.
