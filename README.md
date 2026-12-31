# Emu-Portal

One web address for Nintendo DS, 3DS, Wii, PlayStation, Super Nintendo (SNES), Nintendo 64, Game Boy Advance and Game Boy games. Players sign in, pick a game from your RomM library, and play it in the browser: on the server in their own emulator container (melonDS, Azahar, Dolphin or RetroArch), or on their own device with EmulatorJS. RomM users sign in with the account they already have. Saves are kept per player, and friends can join each other's games.

## Requirements

- Docker with Compose, and an existing RomM server (written against RomM 5.4)
- **An HTTPS address.** The stream does not work over plain `http://`, even at home, because browsers only allow the video features it needs on secure pages.

## Install on ZimaOS

Run these over SSH from this folder.

1. Create a RomM API token: in RomM, open your profile's client API tokens and create one with the `roms.read` and `platforms.read` scopes. Add `tasks.run` if the portal's **Rescan** button should also make RomM scan. Only an admin's token can have it, and it allows running any of RomM's tasks, including its cleanup tasks.

2. Create the settings file and fill in `ADMIN_PASSWORD` and `ROMM_API_TOKEN`:

   ```sh
   cp .env.example .env
   chmod 600 .env
   nano .env
   ```

   `HOST_DATA_PATH` and the `HOST_..._ROMS_PATH` settings must be real paths on the ZimaOS host. Docker mounts them into the game containers directly, so paths from inside a container will not work. The portal checks them at startup and refuses to launch games if they are wrong.

3. Start it:

   ```sh
   sudo docker compose up -d --build
   sudo docker compose logs -f emu-portal
   ```

   The first build also compiles four emulator cores, which takes several minutes more on a slow server. The four emulator images download in the background on the first start.

### Coming from DS-Portal

This is the same app with a new name. Stop all games, then remove the old containers and start the new ones:

```sh
sudo docker compose -p ds-portal down --remove-orphans
sudo docker compose up -d --build
```

Accounts, saves, settings and the data folder stay as they are. The other consoles default to the folders next to the DS games in `/media/media/Romm/library/roms` (`snes`, `n64`, `gba`, `gb`, `3ds`, `psx` and `wii`). Add for example `HOST_N64_ROMS_PATH` to `.env` if yours are somewhere else.

## Nginx Proxy Manager

Add a proxy host:

| Setting | Value |
|---|---|
| Domain | your address, for example `play.example.com` |
| Scheme, host, port | `http`, the server's LAN address, `8080` |
| Websockets Support | **on** |
| Cache Assets | off |
| SSL | your certificate, with Force SSL on |

In the **Advanced** tab:

```nginx
proxy_read_timeout 3600s;
proxy_send_timeout 3600s;
proxy_buffering off;
proxy_request_buffering off;
```

Without these, streams can lag or drop after a minute. To use the address at home, your router needs NAT loopback, or add a local DNS record (for example in Pi-hole) pointing the domain at the server.

Only expose the portal through Nginx Proxy Manager. Do not forward port 8080 on your router.

## First use

1. Sign in with the admin account and open **Admin**.
2. Press **Rescan for new games** if the games are not there yet. The portal also updates its list from RomM every 6 hours.
3. Tell your RomM users to sign in with their RomM username and password. Add a local user for anyone without a RomM account. There is no public sign-up.

`ADMIN_USERNAME` and `ADMIN_PASSWORD` are only read when there are no users yet. Change the password later in the portal by clicking your name.

### Adding games

Put the files in the console's ROM folder and press **Rescan for new games** on the Admin page. The portal reads the folders and RomM's list, and names the games it found. They can be played at once.

If the token has the `tasks.run` scope, the portal then has RomM scan these consoles too and adds the names and covers when it is done. Without it, new games are listed by their file name, without a cover, until RomM has scanned them some other way. Only files directly in the ROM folder are found like this, except for PlayStation and Wii games, which can each have a folder of their own. Other games in subfolders appear once RomM lists them.

### Adding consoles

**Admin > Consoles** lists the consoles RomM has that are not in the portal yet. Choose one, choose its folder inside `HOST_LIBRARY_PATH`, and add it. These can be added: Game Boy Color, NES, Virtual Boy, Mega Drive, Master System, Game Gear, TurboGrafx-16, Neo Geo Pocket (Color), WonderSwan (Color), Atari 2600, 5200 and 7800, Lynx and Jaguar. They are offline only. Other consoles, such as the Switch, have no emulator that runs in a browser. Removing one again keeps the files and everyone's saves.

**Rescan for new games** only checks the consoles listed there whose folder the portal can read, and only asks RomM to scan those.

Every rescan, and the update every 6 hours, also takes over what changed in RomM for games you already have: names, covers, genres, regions and ratings. The portal's own tables come first for genres, and are the only source for player counts. RomM is not asked to look its games up again. To get newer details from its providers, refresh them in RomM first, then rescan here.

### Several ROMs of one game

The library shows each game once per console. If there are several ROMs of it, **Play** asks which version to use and suggests the one you played last, or else a finished USA or World release with the highest revision. Copies of the very same ROM, such as a `.n64` and a `.z64` file, are not offered separately.

ROMs belong together if their file names match apart from the parts in brackets, if the files are identical, or if both RomM's name and the code in the cartridge agree. No files are changed or deleted. Saves are named after the ROM file, so versions with different file names have their own saves.

### Signing in with RomM

The first time a RomM user signs in, the portal creates their account and save folder. RomM checks the password each time. The portal does not store the password, or any token from signing in.

| Setting in `.env` | Default | Effect |
|---|---|---|
| `ROMM_AUTH_ENABLED` | `true` | Allow sign-in with RomM accounts |
| `ROMM_AUTH_ALLOWED_ROLES` | empty | Comma-separated RomM roles that may sign in. Empty allows every enabled user. RomM 5.4 has only `user` and `admin`. |
| `ROMM_AUTO_PROMOTE_ADMINS` | `false` | Make RomM admins portal admins when their account is first created. Later changes are made on the Admin page. |

- **Local accounts keep working when RomM is offline.** The portal always keeps at least one active local admin.
- **Same name twice:** if a local account already uses a RomM user's name, that RomM user is refused. They are never merged. Delete the local account, or rename one of them in RomM.
- **Renames in RomM** are picked up at the next sign-in. The save folder keeps its original name.
- **To keep a RomM user out, disable them** on the Admin page. A deleted RomM user gets a new account the next time they sign in, along with their old saves if you kept them.
- **Changes in RomM apply at the next sign-in.** Disabling someone in RomM, or changing their password there, does not end a portal session they already have (up to `SESSION_DAYS`). Disable them on the Admin page to cut them off at once.
- **RomM accounts that only use single sign-on (OIDC)** have no password, so they need a local account.
- **If you ever reinstall RomM with an empty database,** its user numbers start again and could match the wrong portal accounts. Set `ROMM_AUTH_ENABLED=false` and sort out the accounts first.

### BIOS files (optional)

Games run without them. DS Download Play needs them, and a few PlayStation games only run properly with one. For the DS, put `bios7.bin`, `bios9.bin` and `firmware.bin` in `HOST_DATA_PATH/bios`. For the PlayStation, put a 512 KB file such as `scph5501.bin` there, one per region (internet play only). Each player gets a copy on their next launch.

## Profiles

Every player can open **Profile and settings** from the menu with their name, at the top right. Emulator settings are used the next time they start a game.

- **Profile:** a picture and a colour. The picture is shown under Playing now, in the chat and in the menu, and pointing at it shows the player's name. The browser makes it a small square JPEG, and only signed-in users can see it. The colour is also used for the DS menu.
- **Games:** what **Play** does without asking, full screen, volume, a sharp or smooth picture (internet play only) and the DS and 3DS screens (per device).
- **Keys:** one set of keyboard keys for all consoles, on the server and offline. T, F, G, H, I, J, K, L, 1 and 2 cannot be chosen because they are the other sticks and buttons of the N64, PlayStation, 3DS and Wii, and M is the microphone in offline play.
- **Controller:** what each button does, for each type of controller (Xbox, DualSense, DualShock 4, Switch Pro, 8BitDo and others) and each console, or for all consoles at once. It works in internet play and offline play, and on every device. During a game, the controller icon in the top bar opens the same settings. 8BitDo controllers in Xbox mode call themselves Xbox controllers and share that profile.
- **Console:** the name, birthday and language that DS and 3DS games see in internet play. The language counts on the Wii too. Console names are unique, because 3DS players with the same name cannot play together.

Settings that a player never touched stay as they are in the emulator.

## Playing together

| Console | Internet play | Whose save counts | Offline play |
|---|---|---|---|
| DS | a console each, connected by itself | everyone's own | yes |
| 3DS | a console each, connected by itself | everyone's own | experimental, up to `OFFLINE_3DS_MAX_MB` |
| SNES | friends join the host's game | the host's | yes |
| N64 | friends play on the host's console, up to 4 players | the host's | yes |
| PlayStation | friends play on the host's console, up to 4 players | the host's | yes, up to `OFFLINE_PSX_MAX_MB` |
| Wii | friends play on the host's console, up to 4 players | the host's | no |
| Game Boy Advance | a console each, linked, for games that support it | everyone's own | yes |
| Game Boy | no | | yes |

### Players and spectators

Spectators see and hear a player's game and can use its party chat. They hold no controller, do not count towards `MAX_CONCURRENT_CONTAINERS`, and do not keep an idle game running. Up to 8 can watch one player. Each uses about as much of the server's upload as a player.

The people icon in the player's top bar lists **Players** and **Spectators**:

- **N64, PlayStation and Wii:** a spectator can press **Take controller** if one is free. If not, they can press **Ask to swap** next to a player. That player sees the request and can press **Swap now** when the match ends. The game goes on, and the two change places in about a second. Players can also give up their controller with **Watch instead**. The host is always player 1.
- **DS, 3DS, SNES and GBA:** everyone has their own console, so a spectator who wants to play presses **Join and play**, and their console starts first.

The top bar also shows the connection. **Via server** is normal: unless you set up [WebRTC](#webrtc-and-turn), streams go through the portal, over the same HTTPS address, so strict routers and firewalls are no problem. If the connection drops, it says **Reconnecting** and the picture comes back by itself while the game goes on.

### WebRTC and TURN

This is optional. WebRTC can lower the delay for friends far away, because the stream does not pass through the portal or your reverse proxy. Set these in `.env` and start the portal again. Games that are already running keep what they started with.

```
TURN_URL=turn:turn.example.com:3478
TURN_USERNAME=emu
TURN_CREDENTIAL=a-long-password
```

Each stream then tries three ways, and the top bar shows which one is in use:

| Shown | The stream goes |
|---|---|
| **Direct** | straight between the player and the server |
| **Relayed** | through the TURN server, because a network blocks the direct way |
| **Via server** | through the portal, because WebRTC did not get through at all |

- **Internet play** and **Join game** ask for the connection. **Direct** is chosen at first, and still changes to the relay by itself where it has to. **Relayed** only uses the TURN server, which can help if a direct connection stutters. Each player chooses for their own stream, also when they share a console.
- The change to **Via server** takes about 15 seconds when a game opens, and about 30 when a connection breaks later. It applies to everyone on the same console, because Selkies uses one way for all. The next games of that player start with it for an hour.
- Taking or giving up a controller opens the stream again, which takes about 2 seconds.
- **Players at home see Relayed?** Set `LAN_ADDRESS` in `.env` to the server's address in your home network, for example `192.168.1.10`. Their devices then connect straight to it, over a UDP port of the server for each running game: 59000 to 59005 with the usual `MAX_CONCURRENT_CONTAINERS` of 6, or from `LAN_UDP_PORT` on. Only WebRTC answers there, encrypted, and only to someone who was let in through the portal. Do not forward these ports on your router. If the server has a firewall, open them for your home network.
- Without `LAN_ADDRESS`, game containers publish no ports. A direct connection is then opened from the inside, which many routers and the firewall of Windows do not allow.
- At home, use the portal's `https://` address too, because browsers only allow controllers over HTTPS. A local DNS record for the domain (for example in Pi-hole) that points at the server keeps that traffic at home.
- You need a TURN server of your own, such as [coturn](https://github.com/coturn/coturn), or a hosted one. Both players and the game containers must be able to reach it. An additional `turns:` address on port 443 gets through the most firewalls.
- A TURN server passes traffic on to any address it can reach. If it runs in your home network, forbid private addresses in its settings (`denied-peer-ip` in coturn), or everyone with the login can reach your other devices through it.
- Players see each other's stream only through the server, so their addresses are not shown to each other. The STUN server sees the address of each player and of your server.

### Nintendo 64

Works like the SNES for players: one starts the game with **Internet play**, friends press **Join game** and hold the next free controller, up to four. Behind that there is only one console. Everyone sees the same picture from the host's container, so friends need no container of their own and do not count towards `MAX_CONCURRENT_CONTAINERS`. All they can send to it is their controller.

The game only sees the host's controller at first. Each friend's is plugged in when they join and unplugged when they leave, so menus show who is really there. Most games notice this at once. For one that only counts controllers when it starts, the host presses **Reset console** in **Multiplayer help**. Friends stay connected, but save in the game first.

The game ends for everyone when the host stops. Keys: arrows = stick, X = A, Z = B, A = Z, I, J, K and L = C buttons, Q = L, W = R, Enter = Start, and T, F, G and H = D-pad.

### PlayStation

Works like the N64. The game sees each friend's controller when they join. A multitap is only plugged in while there is a third or fourth player. If a game does not notice a friend, the host presses **Reset console** in **Multiplayer help**.

- **Files:** `.cue` with its `.bin` files, `.m3u`, `.chd` or `.pbp`, directly in the folder or in a folder per game. A `.bin` without a `.cue` is not listed. The discs of a game are found by an `.m3u`, or by names that only differ in `(Disc 1)`, `(Disc 2)` and so on. They are shown as one game.
- **Games with several discs:** when the game asks for another one, the host presses the disc icon in the top bar. In offline play, the disc menu is in the emulator's bar at the bottom.
- **Keys:** arrows = D-pad, Z = Cross, X = Circle, A = Square, S = Triangle, Q = L1, W = R1, 1 = L2, 2 = R2, Enter = Start, Backspace = Select. In internet play, T, F, G and H are the left stick and I, J, K and L the right one. The controller starts without its sticks, as on the console. L1 + R1 + Select turns them on and off. Offline play only has the controller without sticks.

Each player has one memory card per game. Player counts and genres come from libretro-database, by the serial number on the disc. Translations and hacks keep the number of the original.

### Wii

Works like the N64, with Dolphin. Each friend's Wii Remote is connected when they join. The host's console needs `/dev/dri` (`ENABLE_IGPU=true`), about one processor core and 700 MB of memory. Files can be `.wbfs` (with its `.wbf1`), `.rvz`, `.wia`, `.ciso` or `.iso`. A browser cannot run Wii games, so all of them are played on the server.

Everyone plays with a gamepad, or with the keyboard and mouse. The mouse points the remote. **Play** suggests how to hold the remote for each game and lets the player choose another way: sideways, pointed at the screen, with a Nunchuk, or as a Classic Controller. Friends hold theirs the same way. The keys for each are shown there and in **Multiplayer help**. Dance and motion games such as Just Dance start, but cannot really be played this way.

With **pointed at the screen** and **with a Nunchuk**, A shakes the remote, and holding W while moving the mouse swings it. On a gamepad, the right stick points, X shakes and RB with the right stick swings.

Suggestions, player counts, genres and names come from [GameTDB](https://www.gametdb.com), by the code on the disc. To correct a game, change its line in `backend/app/wii_games.tsv`. Covers come from RomM.

### Game Boy Advance

Only games whose link cable or wireless adapter the emulator (gpSP) supports offer internet play, among them the Pokémon games, Mario Golf, Mario Tennis and Mega Man Battle Network 5 and 6. All others are offline only, even if they had a multiplayer mode on the real console.

1. One player starts the game, and friends press **Join game**. The consoles are linked from the start.
2. Open the link or wireless menu in the game. Let one player go first and wait there: entering at the same moment can fail.

FireRed, LeafGreen and Emerald can be linked with each other, and so can Ruby and Sapphire. **Join game** starts the same game as your friend's. To play your own version, start it with **Internet play**, then join your friend from **Multiplayer help**.

### Nintendo 3DS

1. One player starts the game with **Internet play**. Friends press **Join game**.
2. The consoles connect by themselves within a few seconds, and the top bar says **Connected to**.
3. Open the **local** multiplayer menu inside the game. One player creates a group and the others join it. Modes that used Nintendo's own servers do not work.

Games must be decrypted (`.cci` or `.3ds`). Each player's Azahar uses about 800 MB of memory. If connecting fails, **Multiplayer help** shows the steps in Azahar's own menu. As with melonDS, a small helper (`azahar-link/link.cpp`) presses the buttons and also closes Azahar cleanly. 3DS games without multiplayer can be played on the server too, because many are too much for a browser.

### Super Nintendo

Nothing to set up. One player starts the game with **Internet play**, and friends press **Join game**. They connect by themselves, at any time, as the next player.

- **Friends play on the host's console, with the host's save.** Their own save for that game is not used or changed.
- **When the host stops, the game ends for everyone.** Friends see a notice and can start their own game from it.
- If two players started the same game separately, one can join the other from **Multiplayer help**. That restarts the game of the one who joins, so save first.
- The second controller port is empty until the first friend joins, and again after the last one leaves. Games for three to five players get a multitap in it. A game that is full cannot be joined.
- RetroArch's menu, savestates and shortcut keys are turned off. Keys are the same as on the DS, and players can change them in their profile.

Player counts and genres come from [libretro-database](https://github.com/libretro/libretro-database), matched by the checksum of the ROM. Hacks and bootlegs are usually unknown, so they offer both ways to play and are not listed under **Playing now**. To correct a player count, add a line to `CORRECTIONS` in `backend/app/snes.py`.

### Nintendo DS

1. One player starts the game with **Internet play**. Friends press **Join game**.
2. The consoles connect by themselves within a few seconds. The top bar then says **Connected to** and your friends' names.
3. All players open the wireless or multiplayer menu inside the game. One creates a group and the others join it.

- **If you both started the game yourselves,** one joins the other from **Multiplayer help** or the Party tab in chat. Nothing restarts.
- **If the host leaves,** the next player becomes the host and the others are connected to them. Open the multiplayer menu in the game again.
- **If connecting fails,** the top bar says so and **Multiplayer help** shows the steps in melonDS's own menu: the host chooses **System > Multiplayer > Host LAN game**, the others **Join LAN game**.

Each player has their own container, and melonDS links separate consoles only through its LAN menu. The portal loads a small helper (`melonds-link/link.cpp`) into melonDS that presses those menu buttons. The image is not changed. If a future melonDS does not start with the helper, it is started without it. Set `MELONDS_AUTO_LAN=false` to turn it off.

### Finding games and people

The home page shows rows of games. The **Consoles** button limits it to one of them. Search or use the filters to list every match, including games that are in no row:

- **Recently played:** your own games. **Most popular:** games by how many people here have played them. Both count from when this feature was installed.
- **Recommended:** games you have not played here, by the genres you play, their RomM rating and what others here play.
- **Play together**, **Recently added** (to RomM), and the largest genres. A game is only in the row of its main genre. Its other genres count for **See all**, the **Genres** filter and the search. To move a game, change its line in `backend/app/genres.tsv`, or add one, and update the portal.

Press the players icon on a game's cover to see how it is played together. Games with no multiplayer or online features have no icon.

| Badge | Meaning |
|---|---|
| **Multi-Card** | Everyone starts the game, then joins inside it. No BIOS files needed. |
| **Download Play** | One player hosts and the others join from the DS menu. Needs the BIOS files. |
| **Online** | The game supported Nintendo Wi-Fi Connection. |

Under **Playing now**, each game shows its players' pictures. Point at one to see the name. **Join game**, then **Internet play**, shows who plays and who watches, and lets you join as a **Player** or a **Spectator**. As a player, it starts the same ROM as your friend. Where everyone has their own console, you also choose which of your saves to use. If two players run different versions of one game, both see a warning in the player.

**Chat** opens from the home page or the player's top bar and has three channels:

- **Global:** everyone who is signed in.
- **In game:** everyone playing the same game, whichever version.
- **Party:** only your party. **Join game** puts you in that friend's party. If you both started the game yourselves, one of you joins the other from the Party tab.

Joining or leaving a party in a DS or 3DS game also connects or disconnects the consoles. Each chat keeps its last 50 messages in memory. They are gone after a portal restart. Players whose consoles are connected stay in their party.

**Playing now** only shows friends in games with local multiplayer. Friends in other games are listed by name. Player counts and genres come from [GameTDB](https://www.gametdb.com), matched by the cartridge code in each ROM. If a game is wrong, add a line to `CORRECTIONS` in `backend/app/catalog.py` and update the portal.

Mario Kart DS often shows "An error has occurred" when joining on stock melonDS 1.1, because melonDS drops the request to join if the host's radio is off at that moment. The portal fixes this by running a copy of melonDS with that one time limit raised from 16 to 300 ms. The image itself is not changed, and any other melonDS version runs as it is. Set `MELONDS_LAN_FIX=false` to turn it off.

Default keys: arrows, X = A, Z = B, S = X, A = Y, Q = L, W = R, Enter = Start, Backspace = Select. Gamepads work too. Changes made in melonDS are kept, except for what a player sets in their profile.

### Community Wi-Fi server

For games marked **Online**, the **Use the community Wi-Fi server** box under **Internet play** sets the DS's DNS server to a community replacement for Nintendo Wi-Fi Connection before the game starts. The default is `178.62.43.212`, which [pkmnclassic.net](https://pkmnclassic.net/) gives for Pokémon and which passes other games on to Wiimmfi. Change it with `WFC_DNS`, or set that to `off` to remove the box. Leaving it unticked sets the DNS back to automatic the next time an Online game starts. These servers are run by volunteers. Playing with friends in the portal does not use them.

## Internet play and offline play

**Play** first asks how to play, and then shows the options for that, such as the version, the save and the connection:

| | Internet play | Offline play |
|---|---|---|
| Runs on | the server, in the player's own emulator container | the player's device, in the browser |
| Friends, chat, internet modes | yes | no |
| Counts towards `MAX_CONCURRENT_CONTAINERS` | yes | no |

**Join game** asks the same. **Internet play** joins the friend, and **Offline play** starts the game alone on this device. If a game only offers one of the two, that question is skipped. Games without any multiplayer always use offline play and start straight away (except on the 3DS and Wii, and PlayStation games that are too large), unless the player has a game running on the server. Then the portal first warns that it will close. Games the portal does not know offer both.

Offline play uses [EmulatorJS](https://emulatorjs.org) 4.2.3 with its melonDS, Snes9x, Mupen64Plus-Next, PCSX ReARMed, mGBA and Gambatte cores. They are built into the portal's image, and the player page cannot contact any other server. The browser downloads the game the first time and usually keeps it, so players who are signed in can get at the ROM files. The device needs a browser with WebGL 2, and has to be fast enough to run the game itself. Keys are the same as in internet play, plus M to blow into the microphone, and they can be changed in the emulator's bar at the bottom. PlayStation games are downloaded every time and stay in the browser's memory while they are played, with all their discs. SNES, N64 and PlayStation games see one controller. To play with two on one device, set up keys or a gamepad for player 2 in the emulator's control settings, then start the game again.

**Offline play for the 3DS is experimental.** It uses a pre-release of EmulatorJS (4.3.0-pre) and a build of Azahar for the browser. It needs a fast computer with about 1 GB of free memory. Pilotwings Resort runs at nearly full speed, but Mario Kart 7 only shows a black picture. Use internet play for games that do not work. Larger games than `OFFLINE_3DS_MAX_MB` do not offer it, and 0 turns it off. Data that 3DS games keep outside their save (extra data) is not shared between the browser and the server.

Both ways use the same save:

- Starting offline play stops the player's game on the server first.
- A save made inside an offline game reaches the server within a few seconds. A few SNES games, such as Yoshi's Island, never stop writing to their save memory; theirs is sent every 30 seconds. **Save & exit** waits for it. The connection to the portal is still needed for this. If it drops, the page says so and keeps trying.
- The first save of each offline session backs up the one before it.
- If the save was changed somewhere else in the meantime, nothing is overwritten until the player decides.

## Launch options

**DS and 3DS screens**, under **Profile and settings**, **Games**, sets the layout for the next game: side by side, stacked, or a big main screen. Phones held upright start with stacked. The choice is remembered on each device and replaces any layout set in the emulator's menu.

Games open in full screen, with the portal's bar at the top. Point at an icon to see its name. It has chat, multiplayer help, **Stop & save** and more. **Hide bar** gives the game that space too. Press **Esc** to leave full screen. iPhones do not allow full screen for web pages, so there the game fills the browser window. The game always fills the stream and cannot be minimised or made smaller.

**Touch buttons** appear on phones and tablets while no controller is connected, in internet play and offline play. Held upright, the game is at the top with the buttons below it. Sideways, they lie over its sides. The controller icon in the top bar has settings to always or never show them, their visibility, and to move and resize them. This is kept on each device, by console and orientation.

Set `ROMM_PUBLIC_URL` to the address you open RomM at to get a **RomM** button on each game. It opens the game in RomM's own player, for solo play. Saves are only shared with RomM for players who turn on [Sync romm saves](#syncing-saves-with-romm).

## Saves and data

Players can upload a save with **Saves** in the top menu (at the bottom on phones). DS games take raw `.sav`, DeSmuME `.dsv` and Action Replay `.duc` files, and SNES, N64, GBA and Game Boy games take `.srm`. PlayStation games take memory cards (`.srm`, `.mcr`, `.mcd`, `.gme` or `.vmp`). 3DS and Wii games keep a folder, which is uploaded and downloaded as a zip: the folder named after the title, from Azahar or Citra with its `.metadata` file, or from Dolphin's `Wii/title/00010000`. The save is checked first, and the old one is backed up to `save-backups` (or `n64-save-backups` and so on) in `HOST_DATA_PATH/users/<name>`. The newest 20 backups per game are kept, and players can tick a box to include them in a download.

Players can keep up to 20 saves for each game. If there are several, **Play** asks which one to open. Each shows a picture of the game as it was when the player last left it with **Stop & save** or **Save & exit**. Saves can be renamed and deleted there, and deleted ones go to the backups.

### Syncing saves with RomM

Each player can turn on **Sync romm saves** in their profile, under **Games**, and enter an API key of their own RomM account. They create it in RomM under **Client API Tokens**, with the scopes `me.read`, `assets.read` and `assets.write`. This needs RomM 5.4 and `ROMM_URL`.

- **After a game is stopped,** its save is sent to RomM as a new version. RomM keeps the newest 10 versions the portal sent for each save. Offline play and uploads are sent about 45 seconds after the last change.
- **Before a game starts,** and when its saves are listed, newer saves are fetched from RomM. The save they replace goes to the backups.
- **If a save changed in both places,** the player keeps both: RomM's version is added as another save, with "(RomM)" after its name.
- Each save has a slot of its own in RomM. A slot from RomM keeps its name there, so RomM's own player goes on with the same one.
- Deleting a save in one place does not delete it in the other.
- Of the RomM saves without a slot, only the newest is fetched. Savestates are not synced, and neither are games RomM does not know.
- If RomM cannot be reached, games start and save as usual. The profile shows the problem, and the next sync catches up.

```
HOST_DATA_PATH/
  portal.db                    users and library cache
  bios/                        shared BIOS files
  cores/                       emulator cores and helpers, copied from the portal's image
  users/<name>/config/saves/   that player's DS saves (name as it was at first sign-in)
  users/<name>/snes/saves/     and their SNES saves; the same for n64, psx, gba and gb
  users/<name>/slots/          their other saves for each game, and the pictures
  users/<name>/3ds/            their 3DS, with its saves inside
  users/<name>/wii/            their Wii, with its saves inside
```

- Back up `HOST_DATA_PATH`. Players can pick games and download those saves from **Saves**. One save downloads as a single file, several as a zip.
- Save inside the game first. Stopping a session writes the last in-game save to disk, but does not create one.
- Always stop games through the portal. It asks the emulator to save and quit first, which a plain `docker stop` does not do reliably.
- **Inactive players:** a game on the server is stopped after 15 minutes without input from its player: no key, mouse, touch or controller. The page warns them for the last two minutes, and any input keeps the game open. What they saved inside the game is kept, and the rest is lost, as with **Stop & save**. Admins change the time under **Admin > Inactive players**, from 1 to 1440 minutes. `IDLE_TIMEOUT_MINUTES` is only the value until then.
  - Friends who play on a host's console keep it running while the host is away. A friend who is away leaves it, and their controller is free again.
  - Spectators do not need to press anything, but do not keep a game running either.
  - Having the game run while its page is closed counts as inactive.

## Updating

```sh
sudo docker compose up -d --build
```

Running games survive a portal restart. The latest emulator images are fetched whenever the portal starts, and are used from each player's next launch.

## Troubleshooting

| Problem | Fix |
|---|---|
| "Games cannot start right now" | The message names the cause, usually a wrong `HOST_` path or Docker not being reachable |
| Error mentions `/dev/dri` | Set `ENABLE_IGPU=false` and run `sudo docker compose up -d` |
| "RomM authentication server is currently unreachable" | Check that RomM is running and `ROMM_URL` is right. Local accounts still work. |
| "RomM did not look up names and covers" after a rescan | The message names the reason. For the `tasks.run` scope, create a new RomM token that has it, put it in `.env` and run `sudo docker compose up -d`. |
| Library sync fails | Check `ROMM_URL` and the token's scopes |
| "An error has occurred" when joining in Mario Kart DS | Both players restart the game from the portal, then check that `sudo docker logs emu-portal-user-<name>` says `LAN joining fix applied` |
| DS or 3DS players are not connected by themselves | Stop and start games that were already running before the update. `sudo docker compose logs emu-portal` shows each attempt. |
| "In an archive" on a game | Extract it to a plain file (such as `.nds`, `.sfc` or `.z64`), rescan in RomM, then sync |
| Black screen, or the stream keeps reconnecting | Use the `https://` address and check that Websockets Support is on |
| A Wii game is slow, or stays black | Check that `ENABLE_IGPU` is `true` and that no other game is using the graphics chip |
| Offline play is slow or does not start | The device or browser is not up to it. Try another one, or use internet play if the game offers it. |
| A game closes while starting | `sudo docker compose logs emu-portal`, and `sudo docker logs emu-portal-user-<name>` while it is running |

## Security notes

- The portal reaches Docker only through `docker-socket-proxy`, on a network game containers cannot join. It can still create containers, which amounts to control of the server, so keep admin passwords strong.
- On a shared N64, PlayStation or Wii console, friends reach the host's container only to watch and to send their controller. The portal decides which controller, and blocks everything else. Spectators reach the container of the player they watch, and can send no input at all. Both the portal and Selkies check this. Over WebRTC, input does not pass through the portal: it sets each guest's role and controller as they connect, Selkies refuses everything else, and a change of seats ends the old connection at once.
- With `TURN_URL` set, every signed-in user's browser receives the TURN login, because it connects to that server itself. Use a login made for this, and change it when you remove someone you do not trust.
- API keys for **Sync romm saves** are stored unencrypted in `portal.db`, because the portal needs them while the player is away. That includes your backups of it. Only the portal's user can read the file, and a key is never sent back to a browser. Turning the option off deletes the key here; revoke it in RomM as well if it may have leaked.
- Streams have no password of their own. They publish no ports, except for WebRTC if you set `LAN_ADDRESS`, and the portal only lets players open their own. Terminals, sudo and file transfer are disabled inside game containers so nobody can reach a neighbour's stream from there.

## Licences

Emu-Portal's own code is free to use, change and share under the [MIT licence](LICENSE). That does not cover the work of others, which keeps its own terms:

- **Game tables:** some of the `.tsv` files in `backend/app` contain data from other projects. The source, and the licence where there is one, is at the top of each file and below.
- **The Docker image you build** also contains emulators. Most are under the GPL, and Snes9x and Genesis Plus GX only allow **non-commercial** use. Keep to their terms if you pass a built image on.

The details:

- The portal's image includes EmulatorJS and its melonDS core, unmodified, under the GPL-3.0. The licence is at `/player/emulatorjs-4.2.3/LICENSE`. Source: [EmulatorJS](https://github.com/EmulatorJS/EmulatorJS) and [its melonDS core](https://github.com/EmulatorJS/melonDS).
- More cores for the browser, also unmodified: [Mupen64Plus-Next](https://github.com/EmulatorJS/mupen64plus-libretro-nx), [PCSX ReARMed](https://github.com/libretro/pcsx_rearmed) [Gambatte](https://github.com/libretro/gambatte-libretro), [FCEUmm](https://github.com/libretro/libretro-fceumm), [Stella 2014](https://github.com/libretro/stella2014-libretro), [a5200](https://github.com/libretro/a5200), [ProSystem](https://github.com/libretro/prosystem-libretro), [Virtual Jaguar](https://github.com/libretro/virtualjaguar-libretro) and the Beetle cores for the Virtual Boy, TurboGrafx-16, Neo Geo Pocket and WonderSwan (GPL), [Handy](https://github.com/libretro/libretro-handy) (zlib), [Genesis Plus GX](https://github.com/libretro/Genesis-Plus-GX) (**non-commercial** only), [mGBA](https://github.com/mgba-emu/mgba) (MPL-2.0), and [Azahar](https://github.com/rom-weaver/azahar), release `emulatorjs-2127.1.1-rw11` (GPL-3.0).
- For RetroArch it includes [gpSP](https://github.com/libretro/gpsp), [Mupen64Plus-Next](https://github.com/libretro/mupen64plus-libretro-nx) and [PCSX ReARMed](https://github.com/libretro/pcsx_rearmed), all GPL-2.0, built from the commits named in the Dockerfile. `controllers/controllers.c` is added to Mupen64Plus-Next, PCSX ReARMed and the server's Snes9x, to plug in controllers while a game runs, and `controllers/playstation.c` to PCSX ReARMed, to change discs. Their licences are next to them in `/app/cores`.
- It also includes [Snes9x](https://github.com/libretro/snes9x), once for the browser and once for RetroArch. Its licence only allows **non-commercial** use. It is in `/app/cores/LICENSE` in the image.
- `backend/app/snes_games.tsv` and the N64, PlayStation, GBA and Game Boy tables next to it are taken from libretro-database, under CC-BY-SA 4.0. The link support of GBA games comes from gpSP, and the 3DS and Wii tables from [GameTDB](https://www.gametdb.com).

## Development

Offline play needs the emulator files, which only the Docker build fetches. For `npm run dev`, copy them to `emulatorjs-4.2.3` and `emulatorjs-4.3.0-pre` in `frontend/public/player` as in the Dockerfile.

```sh
cd backend && pip install -r requirements-dev.txt && pytest
cd frontend && npm install && npm run dev
```

The tests use stand-ins for Docker, RomM and the stream server, so neither is needed.
