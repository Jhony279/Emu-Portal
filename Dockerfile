# --- web interface ---
FROM node:24-alpine AS web
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-fund --no-audit
COPY frontend/ ./
RUN npm run build

# --- emulators for offline play. EmulatorJS and most cores are GPL-3.0 or GPL-2.0, mGBA is MPL-2.0,
# --- and Snes9x, Genesis Plus GX and some others are non-commercial. 4.3.0-pre is only used for the 3DS, which 4.2.3 cannot run.
FROM node:24-alpine AS emulator
WORKDIR /src
RUN set -eu; \
  npm=https://registry.npmjs.org/@emulatorjs; \
  github=https://github.com; \
  wget -q -O app.tgz "$npm/emulatorjs/-/emulatorjs-4.2.3.tgz"; \
  for core in melonds snes9x mupen64plus_next pcsx_rearmed mgba gambatte \
    a5200 beetle_vb fceumm genesis_plus_gx handy mednafen_ngp mednafen_pce mednafen_wswan prosystem stella2014 virtualjaguar; do \
    wget -q -O "$core.tgz" "$npm/core-$core/-/core-$core-4.2.3.tgz"; \
  done; \
  wget -q -O app43.tgz "$github/EmulatorJS/EmulatorJS/archive/refs/tags/v4.3.0-pre.tar.gz"; \
  azahar="$github/rom-weaver/azahar/releases/download/emulatorjs-2127.1.1-rw11"; \
  for file in azahar-thread-wasm.data azahar.json; do wget -q -O "$file" "$azahar/$file"; done; \
  { \
    echo "8033a18a3398cae5efd7a4c12a633b10672435977290959633d671365b589639  app.tgz"; \
    echo "6cbd17e0019bd0896265b2d03490a9f14627335ece3daeb6208ff89ee08d0045  melonds.tgz"; \
    echo "0b8481c27fb929693e3c8fa3aa8773c173fa9e220c5a5b84bec234cf451a765b  snes9x.tgz"; \
    echo "2b8952aabbe32dc620cbde31b4456a16d7ff96116f471283699dc9ae09724417  mupen64plus_next.tgz"; \
    echo "d641b90c4d4bea0a29e55803a5bc7bd02eb9980e7b4684be6e64618ff165d923  pcsx_rearmed.tgz"; \
    echo "9ea664b4f998f6304a49c31a427206e2c12a3c1aa3652765ec5aa6db42cad529  mgba.tgz"; \
    echo "2edc2ed30fb18da28f67e95209a25f18307913a7eaba693d0d8481986c2fdd32  gambatte.tgz"; \
    echo "54585ff9e5f4dec7b47eb5bdd4bb93ced631db320f52c5d7e47993a6666d8707  a5200.tgz"; \
    echo "ba60ad6815e8a340696d1d3549fca687e86dba328889f68d9b9683c9c0c978a7  beetle_vb.tgz"; \
    echo "72d7ec8a1cace14448b9f2e177e64a37120543e117d274072b02b67576d54025  fceumm.tgz"; \
    echo "3f4ac27829f3a86734cb1b27f62078a1f1413f08cb0bb7e421b95aec31a0dfa3  genesis_plus_gx.tgz"; \
    echo "fc4aa7505b0ecf1f468e08761d64291377c2400867aec104664e6f51ce3d6966  handy.tgz"; \
    echo "9436a370c4e21b5dbb18047b097b6664c608e0ed34b0ba4fe03fd0ee61c07be2  mednafen_ngp.tgz"; \
    echo "b2278bd189006a7cb45ad87f8dcf3176040ecef1e079e9c1417e3de8e2683582  mednafen_pce.tgz"; \
    echo "0fdb858f904681c51bf46a21fa0d7cfd9ecf8c8b68d385cd592dc444bf3ec4aa  mednafen_wswan.tgz"; \
    echo "01c1d5d2abd1ebf4dfda44ef6531983e53b30b8c7246133af08469b9323a1eb7  prosystem.tgz"; \
    echo "848bc9d4d94eb15ab7477b5bb7bcab8a5dc9cde692177a3a49b653e618589ffb  stella2014.tgz"; \
    echo "1f39e30e700ae7d19dcbe3e9b1110de25188684c796f0140d7cc9e380e63e0c5  virtualjaguar.tgz"; \
    echo "f1c4c6c9ed6327cc50e4fef1775b31cf3524c00931df5478411b99ccd2d19466  app43.tgz"; \
    echo "06556d58d850c44a2c28b3f6d3b1b8ac8f8a588d0c0d9c0b96e8741bdbdd4588  azahar-thread-wasm.data"; \
    echo "c0c3779e962277a1b04836de169f0cdb4aa5bc339cb63cf4664e7f7afffe9517  azahar.json"; \
  } > sums; \
  sha256sum -c sums; \
  mkdir -p app app43 old/cores/reports new/cores/reports; \
  tar -xzf app.tgz -C app --strip-components=1; \
  tar -xzf app43.tgz -C app43 --strip-components=1; \
  cp -r app/data/src app/data/compression app/data/emulator.css app/LICENSE old/; \
  cp -r app43/data/src app43/data/compression app43/data/emulator.css app43/LICENSE new/; \
  for core in melonds snes9x mupen64plus_next pcsx_rearmed mgba gambatte \
    a5200 beetle_vb fceumm genesis_plus_gx handy mednafen_ngp mednafen_pce mednafen_wswan prosystem stella2014 virtualjaguar; do \
    mkdir "$core"; \
    tar -xzf "$core.tgz" -C "$core" --strip-components=1; \
    cp "$core/$core-wasm.data" "$core/$core-legacy-wasm.data" old/cores/; \
    cp "$core/reports/$core.json" old/cores/reports/; \
  done; \
  cp azahar-thread-wasm.data new/cores/; \
  cp azahar.json new/cores/reports/

# --- SNES core for internet play (Snes9x, non-commercial licence). RetroArch's image has no cores. ---
FROM buildpack-deps:bookworm AS snes9x
WORKDIR /src
COPY controllers/controllers.c /controllers.c
RUN set -eu; \
  git init -q .; \
  git remote add origin https://github.com/libretro/snes9x.git; \
  git fetch -q --depth 1 origin af870e0e46e02c64818d02db221040cc06d4aafc; \
  git checkout -q FETCH_HEAD; \
  sed -i 's/^void retro_run()/static void emu_portal_core_run()/' libretro/libretro.cpp; \
  cat /controllers.c >> libretro/libretro.cpp; \
  make -s -C libretro -j"$(nproc)"; \
  strip libretro/snes9x_libretro.so

# --- GBA core for internet play (gpSP, GPL-2.0): the one that emulates the wireless adapter and link cable ---
FROM buildpack-deps:bookworm AS gpsp
WORKDIR /src
RUN set -eu; \
  git init -q .; \
  git remote add origin https://github.com/libretro/gpsp.git; \
  git fetch -q --depth 1 origin e887ade1761fbd7622ad0f41e7966741b8e7e8ba; \
  git checkout -q FETCH_HEAD; \
  make -s -j"$(nproc)"; \
  strip gpsp_libretro.so

# --- N64 core for internet play (Mupen64Plus-Next, GPL-2.0) ---
FROM buildpack-deps:bookworm AS mupen64plus
WORKDIR /src
COPY controllers/controllers.c /controllers.c
RUN apt-get update && apt-get install -y --no-install-recommends nasm libgl-dev && rm -rf /var/lib/apt/lists/*
RUN set -eu; \
  git init -q .; \
  git remote add origin https://github.com/libretro/mupen64plus-libretro-nx.git; \
  git fetch -q --depth 1 origin 8623e490a8773fcb6c10f424cebbdb0ac44e88ea; \
  git checkout -q FETCH_HEAD; \
  sed -i 's/^void retro_run (void)/static void emu_portal_core_run(void)/' libretro/libretro.c; \
  cat /controllers.c >> libretro/libretro.c; \
  make -s -j"$(nproc)"; \
  strip mupen64plus_next_libretro.so

# --- PlayStation core for internet play (PCSX ReARMed, GPL-2.0) ---
FROM buildpack-deps:bookworm AS pcsx
WORKDIR /src
COPY controllers/playstation.c controllers/controllers.c /controllers/
RUN set -eu; \
  git init -q .; \
  git remote add origin https://github.com/libretro/pcsx_rearmed.git; \
  git fetch -q --depth 1 origin e18c57469424764a191275868fa292da5899cb42; \
  git checkout -q FETCH_HEAD; \
  sed -i 's/^void retro_run(void)/static void emu_portal_core_run(void)/' frontend/libretro.c; \
  cat /controllers/playstation.c /controllers/controllers.c >> frontend/libretro.c; \
  make -s -f Makefile.libretro -j"$(nproc)"; \
  strip pcsx_rearmed_libretro.so

# --- helpers that connect players, loaded into melonDS, Azahar and Dolphin (Debian's Qt 6.4 headers fit any later Qt 6) ---
FROM buildpack-deps:bookworm AS link
WORKDIR /src
RUN apt-get update && apt-get install -y --no-install-recommends qt6-base-dev && rm -rf /var/lib/apt/lists/*
COPY melonds-link/link.cpp ./melonds-link.cpp
COPY azahar-link/link.cpp ./azahar-link.cpp
COPY dolphin-link/link.cpp ./dolphin-link.cpp
RUN set -eu; \
  qt="/usr/include/$(gcc -dumpmachine)/qt6"; \
  for helper in melonds-link azahar-link dolphin-link; do \
    g++ -std=c++17 -O2 -Wall -fPIC -shared -s -DQT_NO_OPENGL \
      -I"$qt" -I"$qt/QtCore" -I"$qt/QtGui" -I"$qt/QtWidgets" -o "$helper.so" "$helper.cpp"; \
  done

# --- portal ---
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app ./app
COPY backend/entrypoint.sh /entrypoint.sh
COPY --from=web /src/dist ./static
COPY --from=emulator /src/old ./static/player/emulatorjs-4.2.3
COPY --from=emulator /src/new ./static/player/emulatorjs-4.3.0-pre
COPY --from=snes9x /src/LICENSE ./cores/LICENSE
COPY --from=snes9x /src/libretro/snes9x_libretro.so ./cores/
COPY --from=gpsp /src/COPYING ./cores/LICENSE-gpsp
COPY --from=gpsp /src/gpsp_libretro.so ./cores/
COPY --from=mupen64plus /src/LICENSE ./cores/LICENSE-mupen64plus
COPY --from=mupen64plus /src/mupen64plus_next_libretro.so ./cores/
COPY --from=pcsx /src/COPYING ./cores/LICENSE-pcsx
COPY --from=pcsx /src/pcsx_rearmed_libretro.so ./cores/
COPY --from=link /src/melonds-link.so /src/azahar-link.so /src/dolphin-link.so ./cores/
RUN chmod 755 /entrypoint.sh && chmod -R a+rX /app
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/healthz', timeout=4)"]
ENTRYPOINT ["/entrypoint.sh"]
CMD ["python", "-m", "app"]
