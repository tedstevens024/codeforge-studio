"""Natural-language prompt parser for pure-code procedural game asset generation.

Translates free-form prompts like:
  - "rusty bloody industrial metal floor plate PBR 1024"
  - "pixel art medkit icon 64x64"
  - "tactical suppressed shotgun 3d model"
  - "hunched toxic zombie brute 3d"
into structured generation specs without any external AI/LLM dependency.
"""

from __future__ import annotations

import hashlib
import numpy as np
import re
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional, Tuple


RGB = Tuple[int, int, int]


COLOR_KEYWORDS: Dict[str, RGB] = {
    "red": (190, 42, 42),
    "crimson": (150, 22, 32),
    "blood": (125, 16, 18),
    "bloody": (125, 16, 18),
    "orange": (215, 115, 35),
    "rust": (145, 72, 38),
    "rusty": (145, 72, 38),
    "yellow": (225, 195, 45),
    "hazard": (230, 185, 25),
    "gold": (218, 178, 65),
    "golden": (218, 178, 65),
    "brass": (188, 152, 72),
    "green": (58, 150, 68),
    "toxic": (105, 225, 55),
    "acid": (135, 240, 48),
    "moss": (66, 108, 52),
    "mossy": (66, 108, 52),
    "military": (78, 92, 66),
    "olive": (92, 102, 62),
    "camo": (84, 96, 68),
    "cyan": (45, 215, 230),
    "teal": (38, 148, 150),
    "ice": (155, 215, 245),
    "icy": (155, 215, 245),
    "frost": (165, 220, 248),
    "blue": (52, 108, 198),
    "navy": (34, 52, 92),
    "purple": (136, 64, 196),
    "violet": (150, 74, 212),
    "pink": (225, 78, 155),
    "magenta": (215, 45, 165),
    "white": (228, 230, 232),
    "ivory": (225, 218, 198),
    "bone": (212, 204, 182),
    "silver": (182, 188, 195),
    "stainless": (176, 180, 186),
    "chrome": (205, 212, 220),
    "steel": (122, 130, 138),
    "iron": (95, 99, 104),
    "gray": (118, 122, 126),
    "grey": (118, 122, 126),
    "dark": (48, 50, 56),
    "black": (30, 32, 36),
    "obsidian": (28, 26, 36),
    "brown": (122, 82, 50),
    "wood": (138, 94, 56),
    "wooden": (138, 94, 56),
    "tan": (184, 156, 114),
    "sand": (198, 174, 126),
    "desert": (194, 164, 114),
    "concrete": (136, 138, 134),
    "stone": (124, 126, 122),
    "brick": (148, 66, 54),
    "copper": (184, 104, 68),
    "bronze": (156, 112, 62),
    "neon": (45, 240, 220),
    "plasma": (72, 185, 255),
    "lava": (235, 82, 24),
    "fire": (240, 112, 28),
}

MODIFIER_KEYWORDS = {
    "rusty": "rusty",
    "rust": "rusty",
    "rusted": "rusty",
    "bloody": "bloody",
    "blood": "bloody",
    "gore": "bloody",
    "cracked": "cracked",
    "crack": "cracked",
    "damaged": "damaged",
    "worn": "dirty",
    "gritty": "dirty",
    "dirty": "dirty",
    "grime": "dirty",
    "weathered": "dirty",
    "aged": "dirty",
    "old": "dirty",
    "mossy": "mossy",
    "moss": "mossy",
    "overgrown": "mossy",
    "glowing": "glowing",
    "glow": "glowing",
    "emissive": "glowing",
    "neon": "neon",
    "cyberpunk": "neon",
    "scifi": "scifi",
    "sci-fi": "scifi",
    "futuristic": "scifi",
    "clean": "clean",
    "polished": "clean",
    "shiny": "clean",
    "pixel": "pixel_art",
    "8bit": "pixel_art",
    "8-bit": "pixel_art",
    "16bit": "pixel_art",
    "16-bit": "pixel_art",
    "retro": "pixel_art",
    "lowpoly": "low_poly",
    "low-poly": "low_poly",
    "silenced": "silenced",
    "suppressed": "silenced",
    "suppressor": "silenced",
    "scoped": "scoped",
    "scope": "scoped",
    "sniper": "scoped",
    "tactical": "tactical",
    "heavy": "heavy",
    "brute": "heavy",
    "explosive": "explosive",
    "hazard": "hazard",
    "toxic": "toxic",
    "radioactive": "toxic",
    "burnt": "burnt",
    "charred": "burnt",
    "icy": "icy",
    "frozen": "icy",
    "seamless": "seamless",
    "tileable": "seamless",
    "pbr": "pbr",
}

# Ordered keyword -> (category, archetype, combo_zombo_target)
MODEL_3D_PATTERNS: List[Tuple[List[str], str, str]] = [
    (["hound", "wolf", "dog", "hellhound", "quadruped", "crawler", "beast", "cerberus"], "quadruped", "assets/models/zombies"),
    (["zombie", "undead", "shambler", "ghoul", "infected", "walker"], "zombie", "assets/models/zombies"),
    (["soldier", "marine", "character", "survivor", "player", "trooper", "humanoid"], "soldier", "assets/models/characters"),
    (["robot", "mech", "drone", "android", "bot"], "robot", "assets/models/characters"),
    (["pistol", "handgun", "m1911", "glock", "beretta", "sidearm", "hand cannon", "handcannon", "desert eagle", "deagle",
      "semi-auto", "semi-automatic", ".50 ae", "50 ae", "luger", "makarov"], "pistol", "assets/models/guns"),
    (["revolver", "magnum", "six-shooter"], "revolver", "assets/models/guns"),
    (["shotgun", "trench", "double barrel", "boomstick"], "shotgun", "assets/models/guns"),
    (["smg", "mp40", "thompson", "submachine", "uzi"], "smg", "assets/models/guns"),
    (["sniper", "marksman", "bolt action"], "sniper", "assets/models/guns"),
    (["rifle", "assault", "ak47", "m4", "carbine", "gun", "weapon"], "rifle", "assets/models/guns"),
    (["sword", "broadsword", "longsword", "greatsword", "claymore", "katana", "blade", "machete", "saber", "spear"], "sword", "assets/models/guns"),
    (["axe", "hatchet", "tomahawk", "hammer", "mace"], "axe", "assets/models/guns"),
    (["knife", "dagger", "combat knife"], "knife", "assets/models/guns"),
    (["turret", "sentry"], "turret", "assets/models/props"),
    (["car", "truck", "vehicle", "sedan", "jeep", "suv", "pickup", "tank", "van", "helicopter", "chopper", "ambulance", "police car", "cop car", "swat van"], "car", "assets/models/vehicles"),
    (["bunker", "building", "house", "cabin", "watchtower", "warehouse", "shed", "shack", "fort", "gas station", "petrol station", "corner store", "convenience store", "general store", "grocery store", "storefront", "shop front", "shopfront", "diner", "garage", "guard tower", "lookout tower", "cottage"], "building", "assets/models/props"),
    (["barrel", "drum", "oil drum", "canister"], "barrel", "assets/models/props"),
    (["crate", "box", "chest", "mystery box", "supply"], "crate", "assets/models/props"),
    (["ammo", "ammunition", "ammo box", "ammo crate"], "ammo_box", "assets/models/props"),
    (["lamp", "light", "lantern", "ceiling lamp", "street light"], "lamp", "assets/models/props"),
    (["medkit", "first aid", "health pack"], "medkit_3d", "assets/models/props"),
    (["barricade", "barrier", "sandbag", "roadblock"], "barricade", "assets/models/props"),
    (["pillar", "column", "post"], "pillar", "assets/models/props"),
    (["fence", "gate", "railing"], "fence", "assets/models/props"),
    (["tombstone", "gravestone", "grave", "headstone"], "tombstone", "assets/models/props"),
    (["tree", "pine", "oak", "dead tree"], "tree", "assets/models/props"),
    (["rock", "boulder", "stone", "crystal"], "rock", "assets/models/props"),
    (["table", "desk", "bench", "workbench"], "table", "assets/models/props"),
    (["bottle", "perk", "flask", "potion"], "bottle_3d", "assets/models/props"),
]

TEXTURE_2D_PATTERNS: List[Tuple[List[str], str, str]] = [
    (["metal plate", "diamond plate", "steel plate", "grate", "industrial metal", "metal floor"], "metal_plate", "assets/textures/floors"),
    (["brick", "bricks", "masonry", "cinderblock"], "bricks", "assets/textures/walls"),
    (["tile", "tiles", "ceramic", "subway tile", "bathroom"], "tiles", "assets/textures/walls"),
    (["concrete", "cement", "bunker", "asphalt", "pavement"], "concrete", "assets/textures/walls"),
    (["plank", "planks", "wood", "wooden", "timber", "floorboard"], "wood_planks", "assets/textures/floors"),
    (["stone", "cobble", "cobblestone", "dungeon", "slate"], "stone_blocks", "assets/textures/walls"),
    (["grass", "turf", "meadow", "moss", "foliage"], "grass", "assets/textures/floors"),
    (["dirt", "mud", "soil", "ground", "earth", "sand", "gravel"], "dirt", "assets/textures/floors"),
    (["hazard", "stripe", "stripes", "caution", "warning"], "hazard_stripes", "assets/textures/walls"),
    (["sci-fi", "scifi", "panel", "hull", "tech", "circuit", "cyber"], "scifi_panel", "assets/textures/walls"),
    (["flesh", "gore", "organic", "vein", "bio"], "organic_flesh", "assets/textures/walls"),
    (["camo", "camouflage", "fabric", "cloth", "tarp"], "camo", "assets/textures/walls"),
    (["rust", "corroded", "scrap", "metal"], "metal_plate", "assets/textures/floors"),
]

SPRITE_2D_PATTERNS: List[Tuple[List[str], str, str]] = [
    (["crosshair", "reticle", "sight", "aim"], "crosshair", "assets/sprites"),
    (["potion", "health potion", "mana potion", "elixir"], "potion", "assets/sprites"),
    (["medkit", "health", "first aid", "bandage"], "medkit", "assets/sprites"),
    (["ammo", "bullet", "shell", "magazine", "cartridge"], "ammo_icon", "assets/sprites"),
    (["potion", "bottle", "perk", "soda", "elixir", "flask"], "potion", "assets/sprites"),
    (["skull", "death", "zombie icon", "headshot"], "skull", "assets/sprites"),
    (["heart", "life", "hp"], "heart", "assets/sprites"),
    (["muzzle", "flash", "spark", "explosion", "blast", "fireball"], "muzzle_flash", "assets/sprites"),
    (["blood", "splatter", "decal", "stain"], "blood_splatter", "assets/sprites"),
    (["gem", "crystal", "diamond", "coin", "pickup", "star"], "gem", "assets/sprites"),
    (["shield", "armor", "badge", "emblem", "crest", "perk icon"], "shield_badge", "assets/sprites"),
    (["character", "hero", "heroine", "player", "npc", "villager", "knight", "paladin", "warrior", "fighter", "mage", "wizard",
      "sorcerer", "witch", "warlock", "necromancer", "cleric", "priest", "archer", "ranger", "hunter", "elf", "rogue", "thief",
      "assassin", "ninja", "bandit", "soldier", "marine", "trooper", "zombie", "undead", "ghoul", "skeleton", "lich", "orc",
      "goblin", "troll", "ogre", "robot", "android", "cyborg", "adventurer", "person", "man", "woman"], "character", "assets/sprites/characters"),
    (["creature", "monster", "enemy", "slime", "blob", "ooze", "bat", "ghost", "spirit", "phantom", "wraith", "spider",
      "beholder", "eyeball", "dragon", "wyvern", "imp", "demon", "critter", "mob"], "creature", "assets/sprites/enemies"),
    (["sword", "axe", "knife", "dagger", "bow", "longbow", "crossbow", "staff", "wand", "hammer", "mace", "spear", "gun icon", "weapon icon"], "weapon_icon", "assets/sprites"),
    (["button", "panel", "frame", "hud", "ui", "bar"], "ui_panel", "assets/sprites"),
]


@dataclass
class AssetSpec:
    prompt: str
    category: str  # "texture_2d" | "sprite_2d" | "model_3d"
    archetype: str
    filename_slug: str
    resolution: int
    seed: int
    primary_color: RGB
    secondary_color: RGB
    accent_color: RGB
    modifiers: List[str] = field(default_factory=list)
    combo_zombo_target: str = "assets/generated"
    pbr_maps: bool = True
    pixel_art: bool = False
    surface_role: str = "wall"  # "floor" or "wall" for textures
    positive_prompt: str = ""
    negative_prompt: str = ""

    def to_dict(self) -> Dict:
        return asdict(self)


def _extract_resolution(text: str, category: str, is_pixel_art: bool) -> int:
    m = re.search(r"\b(\d{2,4})\s*[xX×]\s*(\d{2,4})\b", text)
    if m:
        val = int(m.group(1))
        return max(16, min(2048, val))
    if re.search(r"\b2k\b", text):
        return 2048
    if re.search(r"\b1k\b", text):
        return 1024
    for size in (2048, 1024, 512, 256, 128, 64, 32, 16):
        if re.search(rf"\b{size}\b", text):
            return size
    if category == "sprite_2d":
        return 64 if is_pixel_art else 256
    return 512


def _extract_seed(prompt: str, override_seed: Optional[int] = None) -> int:
    if override_seed is not None:
        return int(override_seed) & 0x7FFFFFFF
    m = re.search(r"\bseed[:=\s]+(\d+)\b", prompt.lower())
    if m:
        return int(m.group(1)) & 0x7FFFFFFF
    digest = hashlib.sha256(prompt.strip().lower().encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") & 0x7FFFFFFF


# Phrases that contain a colour word but name a part, not the asset's colour. "m4 rifle with red dot sight" once
# came out as a bright red rifle because "red" was read as its main colour.
NON_COLOR_PHRASES = (
    "red dot", "red-dot", "reddot", "red laser", "green laser", "laser sight", "glowing red eyes", "red eyes",
    "green eyes", "glowing green eyes", "white phosphorus", "black powder", "white noise", "red cross",
    "green tritium", "tritium", "night sights", "silver bullet",
    "desert eagle", "deagle", "desert tech", "black widow", "red ryder", "green beret",
)


def _strip_non_color_phrases(text: str) -> str:
    t = text.lower()
    for ph in sorted(NON_COLOR_PHRASES, key=len, reverse=True):
        t = t.replace(ph, " ")
    return t


PART_WORDS_RE = (r"(stock|stocks|grip|grips|handle|handles|handguard|pump|forend|fore-end|furniture|sights?|panels?|scope|"
                 r"strap|sling|trim|accents?|inlays?|engravings?|bolt|trigger|magazine|mag|eyes|eye|lens|lenses|laces|"
                 r"buttons?|stripes?|logo|decals?|lights?|glow|bulb|flame|blade edge|cores?|orbs?|gems?|crystals?|veins?|runes?)")


def main_color_words(text: str) -> List[str]:
    """Colour words that describe the WHOLE asset, in prompt order. Colours of one part ("wooden stock",
    "red eyes", "red dot sight") are left out: QA must not demand a red rifle for "m4 with red dot sight"."""
    t = _strip_non_color_phrases(text)
    hits: List[Tuple[int, int, str]] = []
    taken: List[Tuple[int, int]] = []
    for kw in sorted(COLOR_KEYWORDS.keys(), key=len, reverse=True):
        for m in re.finditer(rf"\b{re.escape(kw)}\b", t):
            if any(a < m.end() and m.start() < b for a, b in taken):
                continue
            taken.append((m.start(), m.end()))
            hits.append((m.start(), m.end(), kw))
    hits.sort()
    return [kw for a, b, kw in hits if not re.match(rf"\s+(?:\w+\s+)?{PART_WORDS_RE}\b", t[b:b + 30])]


def _extract_colors(text: str, archetype: str) -> Tuple[RGB, RGB, RGB]:
    found: List[RGB] = []
    text = _strip_non_color_phrases(text)
    # Every colour word with its position (longest keywords first, so "dark red" wins over "red").
    hits: List[Tuple[int, int, str]] = []
    taken: List[Tuple[int, int]] = []
    for kw in sorted(COLOR_KEYWORDS.keys(), key=len, reverse=True):
        for m in re.finditer(rf"\b{re.escape(kw)}\b", text):
            if any(a < m.end() and m.start() < b for a, b in taken):
                continue
            taken.append((m.start(), m.end()))
            hits.append((m.start(), m.end(), kw))
    hits.sort()
    # On a gun, a colour that belongs to one part ("wooden stock", "brown grip", "red dot") is an accent, never the
    # main colour: "pump shotgun with wooden stock" once came out brown from muzzle to stock.
    part_words = r"(stock|stocks|grip|grips|handle|handles|handguard|pump|forend|fore-end|furniture|sights?|panels?|scope|strap|sling|trim|accents?|inlays?|engravings?|bolt|trigger|magazine|mag)"
    is_gun = archetype in ("pistol", "revolver", "shotgun", "smg", "rifle", "sniper")
    main, accent = [], []
    for a, b, kw in hits:
        rgb = COLOR_KEYWORDS[kw]
        if is_gun and re.match(rf"\s+(?:\w+\s+)?{part_words}\b", text[b:b + 30]):
            accent.append(rgb)
        else:
            main.append(rgb)
    if is_gun and not main and accent:
        main = []  # the receiver keeps the archetype's metal colour; the part colour becomes the second colour
        defaults_first = True
    else:
        defaults_first = False
    for rgb in main + accent:
        if rgb not in found:
            found.append(rgb)

    # Archetype-aware defaults
    defaults: Dict[str, Tuple[RGB, RGB, RGB]] = {
        "metal_plate": ((104, 110, 118), (68, 72, 78), (156, 84, 42)),
        "bricks": ((142, 64, 52), (102, 98, 92), (82, 42, 36)),
        "tiles": ((165, 58, 52), (92, 88, 86), (205, 198, 190)),
        "concrete": ((132, 134, 128), (92, 95, 90), (168, 166, 158)),
        "wood_planks": ((132, 88, 52), (86, 56, 32), (164, 120, 74)),
        "stone_blocks": ((118, 122, 118), (74, 78, 76), (154, 156, 148)),
        "grass": ((68, 118, 52), (48, 86, 36), (112, 146, 62)),
        "dirt": ((118, 88, 62), (78, 56, 38), (148, 122, 88)),
        "hazard_stripes": ((224, 178, 28), (34, 34, 36), (150, 76, 36)),
        "scifi_panel": ((76, 88, 102), (42, 48, 58), (48, 224, 240)),
        "organic_flesh": ((138, 48, 52), (82, 24, 28), (186, 98, 92)),
        "camo": ((78, 94, 62), (52, 62, 42), (124, 108, 74)),
        "pistol": ((52, 56, 62), (34, 36, 40), (165, 148, 112)),
        "revolver": ((138, 144, 152), (112, 70, 42), (74, 78, 84)),
        "shotgun": ((58, 62, 68), (118, 74, 42), (168, 132, 64)),
        "smg": ((54, 58, 62), (38, 40, 44), (112, 84, 54)),
        "rifle": ((62, 68, 62), (36, 38, 40), (122, 92, 58)),
        "sniper": ((68, 78, 62), (34, 36, 38), (48, 195, 220)),
        "zombie": ((104, 122, 92), (74, 64, 58), (225, 58, 42)),
        "soldier": ((76, 92, 66), (48, 52, 46), (188, 152, 118)),
        "robot": ((114, 124, 138), (52, 58, 68), (45, 225, 245)),
        "barrel": ((178, 42, 38), (224, 184, 42), (62, 64, 68)),
        "crate": ((142, 98, 58), (94, 62, 36), (72, 76, 82)),
        "ammo_box": ((74, 92, 60), (48, 58, 42), (218, 184, 54)),
        "lamp": ((68, 72, 78), (42, 44, 48), (255, 225, 145)),
        "crosshair": ((64, 245, 120), (255, 255, 255), (240, 58, 58)),
        "medkit": ((230, 232, 236), (205, 38, 42), (72, 78, 86)),
        "potion": ((58, 215, 92), (188, 228, 245), (142, 96, 56)),
        "skull": ((218, 212, 194), (44, 40, 38), (185, 36, 36)),
        "heart": ((215, 36, 52), (138, 18, 32), (255, 145, 160)),
        "muzzle_flash": ((255, 238, 145), (255, 132, 28), (255, 255, 240)),
        "blood_splatter": ((138, 16, 20), (82, 8, 12), (182, 28, 32)),
        "gem": ((56, 198, 245), (28, 112, 192), (215, 248, 255)),
        "shield_badge": ((188, 152, 62), (48, 58, 82), (235, 215, 130)),
    }
    d1, d2, d3 = defaults.get(archetype, ((124, 132, 142), (68, 74, 82), (225, 165, 58)))
    if defaults_first:
        found = [d1] + found
    c1 = found[0] if len(found) >= 1 else d1
    c2 = found[1] if len(found) >= 2 else d2
    c3 = found[2] if len(found) >= 3 else d3
    return c1, c2, c3


def _make_slug(prompt: str, archetype: str) -> str:
    words = re.findall(r"[a-z0-9]+", prompt.lower())
    stop = {
        "a", "an", "the", "make", "create", "generate", "me", "for", "my", "game",
        "with", "and", "of", "in", "on", "to", "asset", "model", "3d", "2d",
        "texture", "sprite", "icon", "pbr", "glb", "png", "seamless", "tileable",
    }
    kept = [w for w in words if w not in stop and not re.fullmatch(r"\d+(x\d+)?", w)]
    base = "_".join(kept[:4]) if kept else archetype
    if archetype not in base and archetype in {"pistol", "revolver", "shotgun", "smg", "rifle", "sniper", "zombie"}:
        base = f"{base}_{archetype}"
    return base[:48].strip("_") or archetype


def parse_prompt(
    prompt: str,
    mode_override: Optional[str] = None,
    resolution_override: Optional[int] = None,
    seed_override: Optional[int] = None,
    positive_prompt: str = "",
    negative_prompt: str = "",
) -> AssetSpec:
    pos_text = (positive_prompt or "").strip().lower()
    neg_text = (negative_prompt or "").strip().lower()
    text = f"{prompt.strip().lower()} {pos_text}".strip()

    # Extract modifiers from main + positive prompt, then remove any blocked by negative prompt
    mods: List[str] = []
    for kw, tag in MODIFIER_KEYWORDS.items():
        if re.search(rf"\b{re.escape(kw)}\b", text) and tag not in mods:
            mods.append(tag)
    if neg_text:
        blocked = set()
        for kw, tag in MODIFIER_KEYWORDS.items():
            if re.search(rf"\b{re.escape(kw)}\b", neg_text):
                blocked.add(tag)
        mods = [m for m in mods if m not in blocked]

    is_pixel_art = "pixel_art" in mods

    # Detect explicit category hints
    explicit_3d = bool(re.search(r"\b(3d|glb|gltf|obj|mesh|model|low[- ]?poly|viewmodel|prop)\b", text))
    explicit_tex = bool(re.search(r"\b(texture|pbr|material|seamless|tileable|wall|floor|ground|surface|albedo|normal map)\b", text))
    explicit_sprite = bool(re.search(r"\b(2d|sprite|icon|hud|ui|reticle|crosshair|decal|pixel|badge|emblem|sheet|overlay)\b", text))

    category = mode_override if mode_override in {"texture_2d", "sprite_2d", "model_3d"} else ""
    archetype = ""
    target = "assets/generated"

    def _match_list(patterns: List[Tuple[List[str], str, str]]) -> Optional[Tuple[str, str]]:
        best = None
        best_len = 0
        for keywords, arch, tgt in patterns:
            for kw in keywords:
                if re.search(rf"\b{re.escape(kw)}\b", text):
                    if len(kw) > best_len:
                        best = (arch, tgt)
                        best_len = len(kw)
        return best

    m3d = _match_list(MODEL_3D_PATTERNS)
    mtex = _match_list(TEXTURE_2D_PATTERNS)
    mspr = _match_list(SPRITE_2D_PATTERNS)

    if not category:
        if explicit_3d and not explicit_tex and not explicit_sprite:
            category = "model_3d"
        elif explicit_tex and not explicit_3d:
            category = "texture_2d"
        elif explicit_sprite and not explicit_3d:
            category = "sprite_2d"
        else:
            # Infer from strongest archetype match
            if m3d and not mtex and not mspr:
                category = "model_3d"
            elif mtex and not m3d and not mspr:
                category = "texture_2d"
            elif mspr and not m3d and not mtex:
                category = "sprite_2d"
            elif explicit_3d:
                category = "model_3d"
            elif explicit_tex:
                category = "texture_2d"
            elif explicit_sprite:
                category = "sprite_2d"
            elif m3d:
                category = "model_3d"
            elif mtex:
                category = "texture_2d"
            elif mspr:
                category = "sprite_2d"
            else:
                category = "texture_2d"

    if category == "model_3d":
        if m3d:
            archetype, target = m3d
        else:
            archetype, target = "crate", "assets/models/props"
    elif category == "texture_2d":
        if mtex:
            archetype, target = mtex
        else:
            archetype, target = "concrete", "assets/textures/walls"
        if re.search(r"\b(floor|ground|road|pavement|deck|grate|dirt|grass|plank)\b", text):
            target = "assets/textures/floors"
            surface_role = "floor"
        else:
            surface_role = "wall"
    else:
        category = "sprite_2d"
        if mspr:
            archetype, target = mspr
        else:
            archetype, target = "shield_badge", "assets/sprites"
        surface_role = "sprite"

    if category != "texture_2d":
        surface_role = "model" if category == "model_3d" else "sprite"

    res = int(resolution_override) if resolution_override else _extract_resolution(text, category, is_pixel_art)
    seed = _extract_seed(prompt, seed_override)
    c1, c2, c3 = _extract_colors(text, archetype)
    slug = _make_slug(prompt, archetype)

    return AssetSpec(
        prompt=prompt.strip(),
        category=category,
        archetype=archetype,
        filename_slug=slug,
        resolution=res,
        seed=seed,
        primary_color=c1,
        secondary_color=c2,
        accent_color=c3,
        modifiers=mods,
        combo_zombo_target=target,
        pbr_maps=(category == "texture_2d"),
        pixel_art=is_pixel_art,
        surface_role=surface_role,
        positive_prompt=(positive_prompt or "").strip(),
        negative_prompt=(negative_prompt or "").strip(),
    )


def seed_varied_spec(spec: "AssetSpec") -> "AssetSpec":
    """Deterministic per-seed variation of colours, so different seeds give visibly different assets.

    Same seed -> identical output (determinism tests still pass); different seed -> a new colour take.
    """
    import colorsys
    import copy

    rng = np.random.default_rng((int(spec.seed) * 2654435761) & 0xFFFFFFFF)
    out = copy.copy(spec)

    def vary(rgb, hue=0.035, sat=0.12, val=0.12):
        r, g, b = [max(0.0, min(1.0, c / 255.0)) for c in rgb]
        h, s, v = colorsys.rgb_to_hsv(r, g, b)
        h = (h + rng.uniform(-hue, hue)) % 1.0
        s = max(0.0, min(1.0, s * (1.0 + rng.uniform(-sat, sat))))
        v = max(0.03, min(1.0, v * (1.0 + rng.uniform(-val, val))))
        return tuple(int(round(c * 255)) for c in colorsys.hsv_to_rgb(h, s, v))

    out.primary_color = vary(spec.primary_color)
    out.secondary_color = vary(spec.secondary_color)
    out.accent_color = vary(spec.accent_color, hue=0.02, sat=0.08, val=0.08)
    return out


def seed_scale_jitter(seed: int, archetype: str) -> Tuple[float, float, float]:
    """Deterministic per-seed proportion change (x, y, z). Guns barely change, props and creatures change more."""
    rng = np.random.default_rng((int(seed) * 40503 + 17) & 0xFFFFFFFF)
    guns = {"pistol", "revolver", "shotgun", "smg", "rifle", "sniper"}
    creatures = {"zombie", "soldier", "robot", "quadruped"}
    amt = 0.03 if archetype in guns else (0.07 if archetype in creatures else 0.10)
    return (1.0 + rng.uniform(-amt, amt), 1.0 + rng.uniform(-amt, amt), 1.0 + rng.uniform(-amt, amt))
