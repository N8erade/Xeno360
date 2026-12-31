# Xeno360

Turns an Xbox 360 game you ripped yourself into a native PC program, then runs it with your choice of
resolution, frame rate and detail. It is a front end for the open source
[ReXGlue SDK](https://github.com/rexglue/rexglue-sdk), which translates the PowerPC code to C++. Clang then
compiles that C++ for your PC.

No game, game file or game code is included here. You need your own copy of the game, ripped from your own disc.
Xeno360 is an independent project and is not affiliated with Microsoft or any game's publisher.

**[Download the newest Xeno360.exe](https://github.com/N8erade/Xeno360/releases/latest)**. Xeno360 is for Windows only for now.

## Expect some games not to work

ReXGlue is early software, and its authors say it is not a one-click way to run every game. A finished
recompile means the code was translated. It does not mean the game will boot, look right or be playable.
Many games need fixes written for that one game.

## Install

You need Windows on a 64-bit Intel or AMD PC, and an internet connection. Allow about 40 GB of free space for the tools and
one large game.

Put `Xeno360.exe` in a folder of its own, such as `C:\Xeno360`, and open it. It is portable. The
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

**From the source folder:** double-click `install-windows.bat`, then use `start-windows.bat`. To build the exe,
see `packaging/build_windows_exe.py`.

Then add your disc image, package file or extracted folder, press **Recompile**, and then **Play**. The Setup page
in the launcher shows what is installed and can install anything missing.

The library shows every game as a card with its next step. **Settings** starts with the choices most people need, and
**Show every setting** opens the rest.

**Pictures.** A game's cover comes from the game itself. Many later discs hold the artwork that the console showed in its
menus, and Xeno360 reads it when you add the game. Every game also has a small picture inside its program, which appears
after the first start, and which the window and the taskbar show while you play. More > Choose a cover picture replaces the
cover with your own.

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
  ignore you, no fall damage, game speed, running speed, jump height, gravity, knife reach, field of view, third
  person, laser sight, hidden weapon and full brightness. World at War also has flying through walls, endless Zombies points,
  and buttons that refill ammo, give every weapon, or load any mission or Zombies map. They work with the USA/Europe discs, and
  with title updates: each recompile finds the player and the game's settings again in the updated code. A cheat that is not
  in your version is marked **Not found in this game**.
- **Syndicate** (2012) has god mode, endless ammo, upgrade points, game speed, moving speed, field of view, a button for each
  weapon and one for each mission. They work with the USA/Europe disc, without a title update.
- **More than 500 other discs and title updates** have community patches from
  [xenia-canary/game-patches](https://github.com/xenia-canary/game-patches): cheats, higher frame rates and picture changes.
  They were made for an emulator that changes the game's instructions. Xeno360 looks there for the file that
  fits your exact disc and title update when you ask for it, and translates each patch into a switch. **Add a file** takes
  a `.patch.toml` you already have. One that needs new code of its own is left out, and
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

## Ultrawide screens

World at War, Modern Warfare 3 and Syndicate draw in the real shape of your screen, such as 21:9 at 3440 × 1440. The view keeps its
height and shows more of the world at the sides. Nothing is cropped, and the menus, crosshair and text keep their proportions.
**Picture shape** under Display is on Automatic, which goes by the screen in fullscreen and by the window otherwise. You can
also choose a shape yourself, or 16:9 as on the console. It counts from the next start of the game.

The game's own picture stays 16:9 inside and has wider pixels then, so choose a render resolution of 3× or 4×. Films and
full-screen images, such as loading screens, are stretched, because they were made for 16:9.

## Smooth frame rate

**Even pacing.** World at War, Modern Warfare 3 and Syndicate wait for the TV's next refresh before they show a frame, so on a fast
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

**Shader preload.** On the Settings tab, press **Preload** under Shader preload to collect shaders before you play. The
game runs in the background without a window or sound, and you can use the PC meanwhile. Pressing Play ends it. It uses an
empty saves folder of its own, so your progress is not touched. World at War and Syndicate go through all their levels,
and see the start of each. Any other game has its buttons pressed for 4 to 10 minutes, which gets through logos and menus
and often into the first level. Shaders of later places are still collected when you get there. With "Preload every game
by itself after a recompile" switched on, this happens for each game you add.

Why the game has to run: a disc holds only part of what the graphics card needs. The game finishes its vertex shaders
while it runs, and decides then which shaders belong together and how they are drawn. None of that can be read from the disc.

If it still stutters: lower the render resolution one step, and keep the disc image on an SSD outside OneDrive or another
folder that is being synchronized. After moving it, use More > Game files have moved.

## The menu in the game

Press **F1** while you play. The menu has the same Display, Frame rate, Detail, Sound and Controls options as the
launcher, including every key. Changes are saved right away. Options marked "After a restart" start the next time you
open the game, and the few marked "Change this in the launcher" cannot change while a game runs. You can pick another
key on the Controls tab. **F3** shows the frame rate, and **F4** opens every setting the SDK has.

A game you recompiled with an older launcher needs one more recompile to get this menu.

## Keyboard and mouse

**World at War and Modern Warfare 3** play like their PC versions. The console versions still hold the PC's own keyboard and
mouse code, which nothing used there, and Xeno360 feeds it:

- **Menus** have a mouse pointer. Lines light up under it, a click chooses, and the wheel scrolls. Escape goes back.
- **Keys** are the PC version's own actions, with separate keys for reload and use, lean, crouch and prone, the wheel and 1 and 2
  for weapons, and more. The Controls tab and the F1 menu have the whole list, and every key can be changed.
- **Aiming** goes through the PC's own mouse code, so sensitivity has the same numbers (5 is its default), and scopes and mounted
  guns slow the mouse as they do there.
- **Messages** name the key, such as "Press F", while you use the keyboard. The button pictures in the menus stay.

It is on from the start, and a controller works at any moment without changing anything. A game needs one recompile for it.

**Syndicate** adds the mouse to the view through its own PC code, so it turns exactly as far as you move it and slows down
with the zoom of the weapon. The keys stand for the buttons of the controller. In its menus there is no pointer: moving the
mouse or the wheel moves the selection, a left click chooses, and a right click or Escape goes back.

**Every other game** uses the way below.

Turn on **Play with keyboard and mouse** on the Controls tab. Every button of the controller has a key there that you
can change. A controller keeps working at the same time.

In other Call of Duty games of that generation, the launcher looks for the function that turns the view and adds the mouse to
it directly, so the view turns exactly as far as you move the mouse.
In vehicles and on some mounted guns the game may only listen to the stick: set **Mouse aiming** to **Right stick** there.
In every other game the mouse always acts as the right stick. The games still show controller buttons on screen.

## PS5 controller

In World at War, Modern Warfare 3 and Syndicate, a PS5 controller (DualSense) does more than vibrate:

- **Speaker.** You hear an empty weapon click, each step of a reload, shells going in, and a grenade: the pin, then ticks
  that speed up as it cooks (not in Syndicate). Windows can only reach the speaker through the **USB cable**, not over Bluetooth.
- **Triggers.** Fire has a pressure point, which goes away when the weapon is empty. Aim is slightly heavier.
- **Light.** Green to red with your health, pulsing when it is low.

Each has a switch under Controls and in the F1 menu, which also shows whether the controller was found and has a button to
test the speaker. The sounds are made by Xeno360, not taken from the game, which still plays its own. If your PC
plays all of its sound through the controller, choose your speakers again under Sound in the Windows settings.

## Updates and DLC

On the **Updates and DLC** tab, add the files you copied from your own console, or a whole folder such as `Content` from
a USB drive. You can also drop them on the window. The launcher keeps the ones made for the selected game.

- **DLC** is unpacked into the game's saves folder and needs no recompile. Its license is taken from the file as it is.
- **A title update** changes the game's code, so the game has to be recompiled after adding or removing one. It has to
  match the edition of your disc (its media ID). Fixes that the launcher knows by position stop applying then, except
  those it can find again: for World at War that is the audio fix, the Nazi Zombies switches and the cheats.
- A mod inside a disc image may stop working with a title update, because mods are made for one version.

## Saves

The **Saves** tab lists what a game has saved, with buttons to back it up, delete it, and bring saves from somewhere else.

- **Automatic backups** are made after you play, when something was saved. The newest 10 are kept for each game. Backups you
  make yourself stay until you delete them. They are ZIP files in the game's `save backups` folder.
- **Restore** replaces everything the game has saved. Before that, and before a save is deleted or replaced, what is there
  gets a backup, so you can always go back.
- **Import** takes a backup made here, a save package from your own console's USB drive, or a folder with saves from the
  Xenia emulator. Some games refuse saves of another player.
- DLC is not part of a backup. Removing a game from the launcher deletes its saves and their backups. Use **Save a copy** first.

## What the launcher repairs by itself

- **Jumps the SDK does not follow.** Some games jump into the middle of other functions, or use jump tables that the SDK
  reads the wrong way. The launcher rewrites those places so they go where the console would go. See `launcher/mend.py`.
- **Missed functions.** After compiling, the launcher starts the program once without a window. It looks through the
  game's data for functions that were missed, and adds them. If the game still reaches one, the launcher adds it and
  recompiles by itself. Press Play again afterwards. Some games need this several times.
- **Script error recovery.** The launcher finds `setjmp` and `longjmp`, which many game engines need, and tells the SDK.
- **Console functions that the SDK does not have.** They get stand-ins that do nothing, so the game can still be built.
- **A compile that fails.** The launcher goes on with fewer jobs when memory runs out, and without its own extra
  features when those do not fit the game.

A game that recompiles does not have to play. How well it plays depends on the ReXGlue runtime, which stands in for the
console's graphics, sound and system. The Compatibility page shows what others have reported.

The log of the last recompile is on the game's Log tab and in its folder, as `recompile.log`.

- **Memory limit.** If a game closes because it ran out of memory, the launcher removes the limit. Press Play again.

## Games with extra fixes

- **Modern Warfare 3** (USA/Europe disc): campaign and Special Ops.
- **World at War** (USA/Europe disc): campaign and Nazi Zombies. The Cheats tab can unlock Nazi Zombies without
  the campaign, or start the game straight in it.
- **Syndicate** (2012, USA/Europe disc): campaign, with cheats, mouse aiming, ultrawide, even pacing and PS5 controller
  effects. These are new and have not been confirmed in every mission.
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
it runs from the source folder, that is `%LOCALAPPDATA%\Recomp`. The recompiled program contains the game's code, so keep it
to yourself, as you would the disc image.

## Tests

`python -m unittest discover tests` uses a small original PowerPC program, not a game. The tests also run on Linux, with
`XENO360_TEST=1`.
`tests\test_windows_installer.ps1` checks the Windows installer without installing anything. `packaging/make_data.py` renews
the lists of community patches and PC versions.

## Making a release

Raise `VERSION` in `launcher/__init__.py`, build the .exe, then publish a release tagged `v` and that version, with the
file attached as `Xeno360.exe`. Every launcher finds it at its next start.
