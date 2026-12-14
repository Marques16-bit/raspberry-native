# Graphic packs and patches (design notes)

**Nothing here is implemented.** These are the maintainer's design notes, kept so they are not lost, with a short list
of gaps found on reading them. The code blocks are sketches: they have never been compiled or run.

## Two parts

* **The offline recompiler** (this repository, runs on a PC): reads the dump, applies the patches, translates the
  game, builds the package.
* **The runtime inside every package** (C/C++ built with the OpenOrbis toolchain): the Horizon HLE, the graphics
  backend, and an overlay menu. The runtime is the same for every game; the patches are the per-game part.

A single core serves both consoles, with a target selector (`NX1` / `NX2`) in the HLE tables, the memory layout and
the shader front end.

## Folder layout

```
patches/
  0100XXXXXXXXXXXX/              <- the game's title id
    performance_ps4.toml         <- resolution, handheld mode, shaders, binary patches
    shaders/
      disable.txt                <- hashes of shaders that are turned off
      a8f92c10.glsl              <- a hand-edited replacement for that shader
```

The build writes the finished package to the data/pkg folder of the workspace, as it already does.

## Per-game file

```toml
# patches/0100XXXXXXXXXXXX/performance_ps4.toml
[meta]
name = "Example game - PS4 base preset"
target_fps = 60

[resolution]
scale_factor = 0.65        # 1080p becomes about 702p
force_handheld_mode = true # the game is told it is in handheld mode

[shaders]
disable = [
    "a8f92c10",            # depth of field
    "44b19e02",            # background particles
]

[binary_patches]
# applied to the ARM64 code BEFORE translation, so it costs nothing at run time
0x0045A210 = "1F 20 03 D5" # NOP
```

* **Static patches** are applied to the code bytes before translation. In this project that means before the C is
  generated. Offsets should be relative to a named module and carry the module's build id, so a patch cannot be applied
  to the wrong version of a game.
* **Resolution:** render targets that look like the 3D scene are multiplied by `scale_factor`, and the viewport and
  scissor follow. Small targets (icons, fonts, most HUD) are left alone.
* **Handheld mode:** the `am` service answers "handheld" so the game picks its lighter settings by itself.
* The Switch 2 area ignores `scale_factor` above 1 and is held at 720p.

## Shaders

1. **Find** the shader blocks in the game's data (`.bnsh` files, engine packs, or by scanning for the vendor headers).
2. **Hash** each original block (a 64-bit hash is safer than CRC32 for a large game). The hash is the name of that
   shader in the patch system.
3. **Translate** the microcode to GLSL or SPIR-V.
4. **Apply the rules:** hash in `disable.txt` -> a minimal shader (the fragment shader discards); a file
   `<hash>.glsl` exists -> use that file; otherwise use the automatic translation.
5. **Compile** for the PS4's graphics backend and put the result in the package.

## Shader hunter (in-game overlay)

Opened with L1 + R1 + Options. It lists the hashes of the shaders drawn in the current frame (typically 50 to 200).
Moving the selection replaces that shader with a solid colour (neon pink) or switches it off, so the player can see what
it does. A button writes the hash to `disable.txt`, or exports the translated GLSL, so the result can be shared as a
pack.

## Sketches

Parser of the per-game file (toml++, header only):

```cpp
#include <iostream>
#include <fstream>
#include <sstream>
#include <vector>
#include <string>
#include <unordered_set>
#include <unordered_map>
#include <cstdint>
#include "toml.hpp"

struct BinaryPatch { uint64_t offset; std::vector<uint8_t> bytes; };

struct GamePatchConfig {
    std::string title_id;
    float resolution_scale = 1.0f;
    bool force_handheld = false;
    std::unordered_set<uint64_t> disabled_shaders;
    std::unordered_map<uint64_t, std::string> custom_shaders;
    std::vector<BinaryPatch> binary_patches;
};

uint64_t ParseHex(const std::string& s) { return std::stoull(s, nullptr, 16); }

std::vector<uint8_t> ParseByteArray(const std::string& s) {
    std::vector<uint8_t> bytes;
    std::istringstream iss(s);
    std::string tok;
    while (iss >> tok) bytes.push_back(static_cast<uint8_t>(std::stoul(tok, nullptr, 16)));
    return bytes;
}

GamePatchConfig LoadPatchConfig(const std::string& toml_path, const std::string& title_id) {
    GamePatchConfig config;
    config.title_id = title_id;
    auto tbl = toml::parse_file(toml_path);

    config.resolution_scale = tbl["resolution"]["scale_factor"].value_or(1.0f);
    config.force_handheld = tbl["resolution"]["force_handheld_mode"].value_or(false);

    if (auto* arr = tbl["shaders"]["disable"].as_array())
        for (auto&& elem : *arr)
            if (auto str = elem.value<std::string>()) config.disabled_shaders.insert(ParseHex(*str));

    if (auto* bin = tbl["binary_patches"].as_table())
        for (auto&& [key, val] : *bin)
            if (auto bytes = val.value<std::string>()) {
                BinaryPatch bp;
                bp.offset = ParseHex(std::string(key.str()));
                bp.bytes = ParseByteArray(*bytes);
                config.binary_patches.push_back(bp);
            }
    return config;
}
```

Shader selection at run time, with the hunter highlight:

```cpp
const char* DUMMY_FRAGMENT_SHADER = R"(#version 300 es
precision mediump float;
void main() { discard; }
)";

const char* HUNTER_HIGHLIGHT_SHADER = R"(#version 300 es
precision mediump float;
out vec4 FragColor;
void main() { FragColor = vec4(1.0, 0.0, 0.8, 1.0); }
)";

class ShaderManager {
    GamePatchConfig active_config;
    std::unordered_map<uint64_t, uint32_t> compiled_programs;   // hash -> GPU handle
    std::unordered_set<uint64_t> active_frame_hashes;           // shaders used this frame
    uint64_t highlighted_shader_hash = 0;                       // chosen in the overlay
public:
    explicit ShaderManager(const GamePatchConfig& cfg) : active_config(cfg) {}
    void BeginFrame() { active_frame_hashes.clear(); }

    uint32_t GetOrCompileShader(uint64_t hash, const std::string& translated_glsl) {
        active_frame_hashes.insert(hash);
        if (highlighted_shader_hash != 0 && hash == highlighted_shader_hash)
            return CompileToPS4GPU(HUNTER_HIGHLIGHT_SHADER);
        if (auto it = compiled_programs.find(hash); it != compiled_programs.end()) return it->second;
        if (active_config.disabled_shaders.count(hash))
            return compiled_programs[hash] = CompileToPS4GPU(DUMMY_FRAGMENT_SHADER);
        if (auto it = active_config.custom_shaders.find(hash); it != active_config.custom_shaders.end())
            return compiled_programs[hash] = CompileToPS4GPU(it->second);
        return compiled_programs[hash] = CompileToPS4GPU(translated_glsl);
    }
    void SetHighlightedShader(uint64_t hash) { highlighted_shader_hash = hash; }
    const std::unordered_set<uint64_t>& GetCurrentFrameShaders() const { return active_frame_hashes; }
private:
    uint32_t CompileToPS4GPU(const std::string& glsl) { return 1; /* backend not chosen yet */ }
};
```

Render-target size hook:

```cpp
void Hook_nvnTextureInitialize(int& width, int& height, bool is_render_target, float scale_factor) {
    if (is_render_target && width >= 1280 && height >= 720) {
        width  = static_cast<int>(width  * scale_factor);
        height = static_cast<int>(height * scale_factor);
    }
}
```

## Gaps in the sketches (found on reading, to fix when this is built)

* The parser never fills `custom_shaders`: nothing reads the `shaders/` folder yet.
* A shader replaced by the dummy is only a fragment shader; a GPU program also needs its vertex stage, so the manager
  has to key on the whole program (vertex + fragment), not on one hash. A discarded fragment also does not save the
  vertex work or the depth writes.
* The hunter returns a new program every frame it is highlighted and never frees it.
* The resolution hook cannot tell a HUD target from a 3D target when both are 1280x720, and after scaling a
  target no longer passes the size test on the next call (dynamic-resolution games). It needs a per-game list.
* The viewport and scissor still have to be scaled where the game sets them; the hook only changes the texture.
* On the PS4 the `.toml` file does not have to be read at all: the PC recompiler can read it (Python's `tomllib`) and
  write the result into a generated header, which keeps a TOML library out of the console build.
* For binary patches, the existing community format for Switch code patches keys them to the executable's build id;
  matching that would let existing patch files be reused. Not checked yet.
