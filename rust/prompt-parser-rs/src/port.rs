//! The Rust port of `generators/prompt_parser.py`: free-form prompt -> AssetSpec, without any AI.
//!
//! An AssetSpec travels as `{"$object": "AssetSpec", "attrs": {...}}` with colours as `{"$tuple": [r, g, b]}`,
//! the form the recording uses for the Python dataclass.

#![forbid(unsafe_code)]

use std::sync::OnceLock;

use codeforge_web::np_random::Generator;
use regex::Regex;
use serde_json::{Map, Value, json};
use sha2::{Digest, Sha256};

type Rgb = (i64, i64, i64);

const COLOR_KEYWORDS: &[(&str, Rgb)] = &[
    ("red", (190, 42, 42)),
    ("crimson", (150, 22, 32)),
    ("blood", (125, 16, 18)),
    ("bloody", (125, 16, 18)),
    ("orange", (215, 115, 35)),
    ("rust", (145, 72, 38)),
    ("rusty", (145, 72, 38)),
    ("yellow", (225, 195, 45)),
    ("hazard", (230, 185, 25)),
    ("gold", (218, 178, 65)),
    ("golden", (218, 178, 65)),
    ("brass", (188, 152, 72)),
    ("green", (58, 150, 68)),
    ("toxic", (105, 225, 55)),
    ("acid", (135, 240, 48)),
    ("moss", (66, 108, 52)),
    ("mossy", (66, 108, 52)),
    ("military", (78, 92, 66)),
    ("olive", (92, 102, 62)),
    ("camo", (84, 96, 68)),
    ("cyan", (45, 215, 230)),
    ("teal", (38, 148, 150)),
    ("ice", (155, 215, 245)),
    ("icy", (155, 215, 245)),
    ("frost", (165, 220, 248)),
    ("blue", (52, 108, 198)),
    ("navy", (34, 52, 92)),
    ("purple", (136, 64, 196)),
    ("violet", (150, 74, 212)),
    ("pink", (225, 78, 155)),
    ("magenta", (215, 45, 165)),
    ("white", (228, 230, 232)),
    ("ivory", (225, 218, 198)),
    ("bone", (212, 204, 182)),
    ("silver", (182, 188, 195)),
    ("stainless", (176, 180, 186)),
    ("chrome", (205, 212, 220)),
    ("steel", (122, 130, 138)),
    ("iron", (95, 99, 104)),
    ("gray", (118, 122, 126)),
    ("grey", (118, 122, 126)),
    ("dark", (48, 50, 56)),
    ("black", (30, 32, 36)),
    ("obsidian", (28, 26, 36)),
    ("brown", (122, 82, 50)),
    ("wood", (138, 94, 56)),
    ("wooden", (138, 94, 56)),
    ("tan", (184, 156, 114)),
    ("sand", (198, 174, 126)),
    ("desert", (194, 164, 114)),
    ("concrete", (136, 138, 134)),
    ("stone", (124, 126, 122)),
    ("brick", (148, 66, 54)),
    ("copper", (184, 104, 68)),
    ("bronze", (156, 112, 62)),
    ("neon", (45, 240, 220)),
    ("plasma", (72, 185, 255)),
    ("lava", (235, 82, 24)),
    ("fire", (240, 112, 28)),
];

const MODIFIER_KEYWORDS: &[(&str, &str)] = &[
    ("rusty", "rusty"),
    ("rust", "rusty"),
    ("rusted", "rusty"),
    ("bloody", "bloody"),
    ("blood", "bloody"),
    ("gore", "bloody"),
    ("cracked", "cracked"),
    ("crack", "cracked"),
    ("damaged", "damaged"),
    ("worn", "dirty"),
    ("gritty", "dirty"),
    ("dirty", "dirty"),
    ("grime", "dirty"),
    ("weathered", "dirty"),
    ("aged", "dirty"),
    ("old", "dirty"),
    ("mossy", "mossy"),
    ("moss", "mossy"),
    ("overgrown", "mossy"),
    ("glowing", "glowing"),
    ("glow", "glowing"),
    ("emissive", "glowing"),
    ("neon", "neon"),
    ("cyberpunk", "neon"),
    ("scifi", "scifi"),
    ("sci-fi", "scifi"),
    ("futuristic", "scifi"),
    ("clean", "clean"),
    ("polished", "clean"),
    ("shiny", "clean"),
    ("pixel", "pixel_art"),
    ("8bit", "pixel_art"),
    ("8-bit", "pixel_art"),
    ("16bit", "pixel_art"),
    ("16-bit", "pixel_art"),
    ("retro", "pixel_art"),
    ("lowpoly", "low_poly"),
    ("low-poly", "low_poly"),
    ("silenced", "silenced"),
    ("suppressed", "silenced"),
    ("suppressor", "silenced"),
    ("scoped", "scoped"),
    ("scope", "scoped"),
    ("sniper", "scoped"),
    ("tactical", "tactical"),
    ("heavy", "heavy"),
    ("brute", "heavy"),
    ("explosive", "explosive"),
    ("hazard", "hazard"),
    ("toxic", "toxic"),
    ("radioactive", "toxic"),
    ("burnt", "burnt"),
    ("charred", "burnt"),
    ("icy", "icy"),
    ("frozen", "icy"),
    ("seamless", "seamless"),
    ("tileable", "seamless"),
    ("pbr", "pbr"),
];

type Patterns = &'static [(&'static [&'static str], &'static str, &'static str)];

const MODEL_3D_PATTERNS: Patterns = &[
    (
        &[
            "hound",
            "wolf",
            "dog",
            "hellhound",
            "quadruped",
            "crawler",
            "beast",
            "cerberus",
        ],
        "quadruped",
        "assets/models/zombies",
    ),
    (
        &[
            "zombie", "undead", "shambler", "ghoul", "infected", "walker",
        ],
        "zombie",
        "assets/models/zombies",
    ),
    (
        &[
            "soldier",
            "marine",
            "character",
            "survivor",
            "player",
            "trooper",
            "humanoid",
        ],
        "soldier",
        "assets/models/characters",
    ),
    (
        &["robot", "mech", "drone", "android", "bot"],
        "robot",
        "assets/models/characters",
    ),
    (
        &[
            "pistol",
            "handgun",
            "m1911",
            "glock",
            "beretta",
            "sidearm",
            "hand cannon",
            "handcannon",
            "desert eagle",
            "deagle",
            "semi-auto",
            "semi-automatic",
            ".50 ae",
            "50 ae",
            "luger",
            "makarov",
        ],
        "pistol",
        "assets/models/guns",
    ),
    (
        &["revolver", "magnum", "six-shooter"],
        "revolver",
        "assets/models/guns",
    ),
    (
        &["shotgun", "trench", "double barrel", "boomstick"],
        "shotgun",
        "assets/models/guns",
    ),
    (
        &["smg", "mp40", "thompson", "submachine", "uzi"],
        "smg",
        "assets/models/guns",
    ),
    (
        &["sniper", "marksman", "bolt action"],
        "sniper",
        "assets/models/guns",
    ),
    (
        &["rifle", "assault", "ak47", "m4", "carbine", "gun", "weapon"],
        "rifle",
        "assets/models/guns",
    ),
    (
        &[
            "sword",
            "broadsword",
            "longsword",
            "greatsword",
            "claymore",
            "katana",
            "blade",
            "machete",
            "saber",
            "spear",
        ],
        "sword",
        "assets/models/guns",
    ),
    (
        &["axe", "hatchet", "tomahawk", "hammer", "mace"],
        "axe",
        "assets/models/guns",
    ),
    (
        &["knife", "dagger", "combat knife"],
        "knife",
        "assets/models/guns",
    ),
    (&["turret", "sentry"], "turret", "assets/models/props"),
    (
        &[
            "car",
            "truck",
            "vehicle",
            "sedan",
            "jeep",
            "suv",
            "pickup",
            "tank",
            "van",
            "helicopter",
            "chopper",
            "ambulance",
            "police car",
            "cop car",
            "swat van",
        ],
        "car",
        "assets/models/vehicles",
    ),
    (
        &[
            "bunker",
            "building",
            "house",
            "cabin",
            "watchtower",
            "warehouse",
            "shed",
            "shack",
            "fort",
            "gas station",
            "petrol station",
            "corner store",
            "convenience store",
            "general store",
            "grocery store",
            "storefront",
            "shop front",
            "shopfront",
            "diner",
            "garage",
            "guard tower",
            "lookout tower",
            "cottage",
        ],
        "building",
        "assets/models/props",
    ),
    (
        &["barrel", "drum", "oil drum", "canister"],
        "barrel",
        "assets/models/props",
    ),
    (
        &["crate", "box", "chest", "mystery box", "supply"],
        "crate",
        "assets/models/props",
    ),
    (
        &["ammo", "ammunition", "ammo box", "ammo crate"],
        "ammo_box",
        "assets/models/props",
    ),
    (
        &["lamp", "light", "lantern", "ceiling lamp", "street light"],
        "lamp",
        "assets/models/props",
    ),
    (
        &["medkit", "first aid", "health pack"],
        "medkit_3d",
        "assets/models/props",
    ),
    (
        &["barricade", "barrier", "sandbag", "roadblock"],
        "barricade",
        "assets/models/props",
    ),
    (
        &["pillar", "column", "post"],
        "pillar",
        "assets/models/props",
    ),
    (
        &["fence", "gate", "railing"],
        "fence",
        "assets/models/props",
    ),
    (
        &["tombstone", "gravestone", "grave", "headstone"],
        "tombstone",
        "assets/models/props",
    ),
    (
        &["tree", "pine", "oak", "dead tree"],
        "tree",
        "assets/models/props",
    ),
    (
        &["rock", "boulder", "stone", "crystal"],
        "rock",
        "assets/models/props",
    ),
    (
        &["table", "desk", "bench", "workbench"],
        "table",
        "assets/models/props",
    ),
    (
        &["bottle", "perk", "flask", "potion"],
        "bottle_3d",
        "assets/models/props",
    ),
];

const TEXTURE_2D_PATTERNS: Patterns = &[
    (
        &[
            "metal plate",
            "diamond plate",
            "steel plate",
            "grate",
            "industrial metal",
            "metal floor",
        ],
        "metal_plate",
        "assets/textures/floors",
    ),
    (
        &["brick", "bricks", "masonry", "cinderblock"],
        "bricks",
        "assets/textures/walls",
    ),
    (
        &["tile", "tiles", "ceramic", "subway tile", "bathroom"],
        "tiles",
        "assets/textures/walls",
    ),
    (
        &["concrete", "cement", "bunker", "asphalt", "pavement"],
        "concrete",
        "assets/textures/walls",
    ),
    (
        &["plank", "planks", "wood", "wooden", "timber", "floorboard"],
        "wood_planks",
        "assets/textures/floors",
    ),
    (
        &["stone", "cobble", "cobblestone", "dungeon", "slate"],
        "stone_blocks",
        "assets/textures/walls",
    ),
    (
        &["grass", "turf", "meadow", "moss", "foliage"],
        "grass",
        "assets/textures/floors",
    ),
    (
        &["dirt", "mud", "soil", "ground", "earth", "sand", "gravel"],
        "dirt",
        "assets/textures/floors",
    ),
    (
        &["hazard", "stripe", "stripes", "caution", "warning"],
        "hazard_stripes",
        "assets/textures/walls",
    ),
    (
        &[
            "sci-fi", "scifi", "panel", "hull", "tech", "circuit", "cyber",
        ],
        "scifi_panel",
        "assets/textures/walls",
    ),
    (
        &["flesh", "gore", "organic", "vein", "bio"],
        "organic_flesh",
        "assets/textures/walls",
    ),
    (
        &["camo", "camouflage", "fabric", "cloth", "tarp"],
        "camo",
        "assets/textures/walls",
    ),
    (
        &["rust", "corroded", "scrap", "metal"],
        "metal_plate",
        "assets/textures/floors",
    ),
];

const SPRITE_2D_PATTERNS: Patterns = &[
    (
        &["crosshair", "reticle", "sight", "aim"],
        "crosshair",
        "assets/sprites",
    ),
    (
        &["potion", "health potion", "mana potion", "elixir"],
        "potion",
        "assets/sprites",
    ),
    (
        &["medkit", "health", "first aid", "bandage"],
        "medkit",
        "assets/sprites",
    ),
    (
        &["ammo", "bullet", "shell", "magazine", "cartridge"],
        "ammo_icon",
        "assets/sprites",
    ),
    (
        &["potion", "bottle", "perk", "soda", "elixir", "flask"],
        "potion",
        "assets/sprites",
    ),
    (
        &["skull", "death", "zombie icon", "headshot"],
        "skull",
        "assets/sprites",
    ),
    (&["heart", "life", "hp"], "heart", "assets/sprites"),
    (
        &["muzzle", "flash", "spark", "explosion", "blast", "fireball"],
        "muzzle_flash",
        "assets/sprites",
    ),
    (
        &["blood", "splatter", "decal", "stain"],
        "blood_splatter",
        "assets/sprites",
    ),
    (
        &["gem", "crystal", "diamond", "coin", "pickup", "star"],
        "gem",
        "assets/sprites",
    ),
    (
        &["shield", "armor", "badge", "emblem", "crest", "perk icon"],
        "shield_badge",
        "assets/sprites",
    ),
    (
        &[
            "character",
            "hero",
            "heroine",
            "player",
            "npc",
            "villager",
            "knight",
            "paladin",
            "warrior",
            "fighter",
            "mage",
            "wizard",
            "sorcerer",
            "witch",
            "warlock",
            "necromancer",
            "cleric",
            "priest",
            "archer",
            "ranger",
            "hunter",
            "elf",
            "rogue",
            "thief",
            "assassin",
            "ninja",
            "bandit",
            "soldier",
            "marine",
            "trooper",
            "zombie",
            "undead",
            "ghoul",
            "skeleton",
            "lich",
            "orc",
            "goblin",
            "troll",
            "ogre",
            "robot",
            "android",
            "cyborg",
            "adventurer",
            "person",
            "man",
            "woman",
        ],
        "character",
        "assets/sprites/characters",
    ),
    (
        &[
            "creature", "monster", "enemy", "slime", "blob", "ooze", "bat", "ghost", "spirit",
            "phantom", "wraith", "spider", "beholder", "eyeball", "dragon", "wyvern", "imp",
            "demon", "critter", "mob",
        ],
        "creature",
        "assets/sprites/enemies",
    ),
    (
        &[
            "sword",
            "axe",
            "knife",
            "dagger",
            "bow",
            "longbow",
            "crossbow",
            "staff",
            "wand",
            "hammer",
            "mace",
            "spear",
            "gun icon",
            "weapon icon",
        ],
        "weapon_icon",
        "assets/sprites",
    ),
    (
        &["button", "panel", "frame", "hud", "ui", "bar"],
        "ui_panel",
        "assets/sprites",
    ),
];

const NON_COLOR_PHRASES: &[&str] = &[
    "red dot",
    "red-dot",
    "reddot",
    "red laser",
    "green laser",
    "laser sight",
    "glowing red eyes",
    "red eyes",
    "green eyes",
    "glowing green eyes",
    "white phosphorus",
    "black powder",
    "white noise",
    "red cross",
    "green tritium",
    "tritium",
    "night sights",
    "silver bullet",
    "desert eagle",
    "deagle",
    "desert tech",
    "black widow",
    "red ryder",
    "green beret",
];

const PART_WORDS_RE: &str = r"(stock|stocks|grip|grips|handle|handles|handguard|pump|forend|fore-end|furniture|sights?|panels?|scope|strap|sling|trim|accents?|inlays?|engravings?|bolt|trigger|magazine|mag|eyes|eye|lens|lenses|laces|buttons?|stripes?|logo|decals?|lights?|glow|bulb|flame|blade edge|cores?|orbs?|gems?|crystals?|veins?|runes?)";
const GUN_PART_WORDS_RE: &str = r"(stock|stocks|grip|grips|handle|handles|handguard|pump|forend|fore-end|furniture|sights?|panels?|scope|strap|sling|trim|accents?|inlays?|engravings?|bolt|trigger|magazine|mag)";

const GUNS: &[&str] = &["pistol", "revolver", "shotgun", "smg", "rifle", "sniper"];

fn re(pat: &str) -> Regex {
    Regex::new(pat).expect("a valid pattern")
}

/// `re.search(rf"\b{re.escape(kw)}\b", text)`
fn has_word(kw: &str, text: &str) -> bool {
    re(&format!(r"\b{}\b", regex::escape(kw))).is_match(text)
}

/// Python's `len()` of a str.
fn plen(s: &str) -> usize {
    s.chars().count()
}

fn char_slice(s: &str, start: usize, end: usize) -> String {
    s.chars()
        .skip(start)
        .take(end.saturating_sub(start))
        .collect()
}

fn byte_to_char(s: &str, b: usize) -> usize {
    s[..b].chars().count()
}

/// COLOR_KEYWORDS sorted longest first (stable, so ties keep the dict's order).
fn colors_by_length() -> &'static Vec<(&'static str, Rgb)> {
    static V: OnceLock<Vec<(&'static str, Rgb)>> = OnceLock::new();
    V.get_or_init(|| {
        let mut v = COLOR_KEYWORDS.to_vec();
        v.sort_by_key(|(k, _)| std::cmp::Reverse(plen(k)));
        v
    })
}

fn color_of(kw: &str) -> Rgb {
    COLOR_KEYWORDS
        .iter()
        .find(|(k, _)| *k == kw)
        .map(|(_, c)| *c)
        .unwrap_or((0, 0, 0))
}

fn strip_non_color_phrases(text: &str) -> String {
    let mut t = text.to_lowercase();
    let mut phrases = NON_COLOR_PHRASES.to_vec();
    phrases.sort_by_key(|p| std::cmp::Reverse(plen(p)));
    for ph in phrases {
        t = t.replace(ph, " ");
    }
    t
}

/// Every colour word in `t` with its (char) span, longest keywords first, without overlaps; sorted by position.
fn color_hits(t: &str) -> Vec<(usize, usize, &'static str)> {
    let mut hits = Vec::new();
    let mut taken: Vec<(usize, usize)> = Vec::new();
    for (kw, _) in colors_by_length() {
        for m in re(&format!(r"\b{}\b", regex::escape(kw))).find_iter(t) {
            let (s, e) = (byte_to_char(t, m.start()), byte_to_char(t, m.end()));
            if taken.iter().any(|&(a, b)| a < e && s < b) {
                continue;
            }
            taken.push((s, e));
            hits.push((s, e, *kw));
        }
    }
    hits.sort();
    hits
}

/// `re.match(rf"\s+(?:\w+\s+)?{part}\b", t[b:b + 30])`
fn followed_by_part(t: &str, b: usize, part: &str) -> bool {
    let window = char_slice(t, b, b + 30);
    re(&format!(r"^\s+(?:\w+\s+)?{part}\b")).is_match(&window)
}

/// Port of `main_color_words` (`generators/prompt_parser.py:291`).
pub fn main_color_words(text: String) -> Result<Vec<String>, String> {
    let t = strip_non_color_phrases(&text);
    Ok(color_hits(&t)
        .into_iter()
        .filter(|&(_, b, _)| !followed_by_part(&t, b, PART_WORDS_RE))
        .map(|(_, _, kw)| kw.to_string())
        .collect())
}

fn archetype_defaults(archetype: &str) -> (Rgb, Rgb, Rgb) {
    match archetype {
        "metal_plate" => ((104, 110, 118), (68, 72, 78), (156, 84, 42)),
        "bricks" => ((142, 64, 52), (102, 98, 92), (82, 42, 36)),
        "tiles" => ((165, 58, 52), (92, 88, 86), (205, 198, 190)),
        "concrete" => ((132, 134, 128), (92, 95, 90), (168, 166, 158)),
        "wood_planks" => ((132, 88, 52), (86, 56, 32), (164, 120, 74)),
        "stone_blocks" => ((118, 122, 118), (74, 78, 76), (154, 156, 148)),
        "grass" => ((68, 118, 52), (48, 86, 36), (112, 146, 62)),
        "dirt" => ((118, 88, 62), (78, 56, 38), (148, 122, 88)),
        "hazard_stripes" => ((224, 178, 28), (34, 34, 36), (150, 76, 36)),
        "scifi_panel" => ((76, 88, 102), (42, 48, 58), (48, 224, 240)),
        "organic_flesh" => ((138, 48, 52), (82, 24, 28), (186, 98, 92)),
        "camo" => ((78, 94, 62), (52, 62, 42), (124, 108, 74)),
        "pistol" => ((52, 56, 62), (34, 36, 40), (165, 148, 112)),
        "revolver" => ((138, 144, 152), (112, 70, 42), (74, 78, 84)),
        "shotgun" => ((58, 62, 68), (118, 74, 42), (168, 132, 64)),
        "smg" => ((54, 58, 62), (38, 40, 44), (112, 84, 54)),
        "rifle" => ((62, 68, 62), (36, 38, 40), (122, 92, 58)),
        "sniper" => ((68, 78, 62), (34, 36, 38), (48, 195, 220)),
        "zombie" => ((104, 122, 92), (74, 64, 58), (225, 58, 42)),
        "soldier" => ((76, 92, 66), (48, 52, 46), (188, 152, 118)),
        "robot" => ((114, 124, 138), (52, 58, 68), (45, 225, 245)),
        "barrel" => ((178, 42, 38), (224, 184, 42), (62, 64, 68)),
        "crate" => ((142, 98, 58), (94, 62, 36), (72, 76, 82)),
        "ammo_box" => ((74, 92, 60), (48, 58, 42), (218, 184, 54)),
        "lamp" => ((68, 72, 78), (42, 44, 48), (255, 225, 145)),
        "crosshair" => ((64, 245, 120), (255, 255, 255), (240, 58, 58)),
        "medkit" => ((230, 232, 236), (205, 38, 42), (72, 78, 86)),
        "potion" => ((58, 215, 92), (188, 228, 245), (142, 96, 56)),
        "skull" => ((218, 212, 194), (44, 40, 38), (185, 36, 36)),
        "heart" => ((215, 36, 52), (138, 18, 32), (255, 145, 160)),
        "muzzle_flash" => ((255, 238, 145), (255, 132, 28), (255, 255, 240)),
        "blood_splatter" => ((138, 16, 20), (82, 8, 12), (182, 28, 32)),
        "gem" => ((56, 198, 245), (28, 112, 192), (215, 248, 255)),
        "shield_badge" => ((188, 152, 62), (48, 58, 82), (235, 215, 130)),
        _ => ((124, 132, 142), (68, 74, 82), (225, 165, 58)),
    }
}

fn extract_colors(text: &str, archetype: &str) -> (Rgb, Rgb, Rgb) {
    let t = strip_non_color_phrases(text);
    let is_gun = GUNS.contains(&archetype);
    let (mut main, mut accent) = (Vec::new(), Vec::new());
    for (_, b, kw) in color_hits(&t) {
        let rgb = color_of(kw);
        if is_gun && followed_by_part(&t, b, GUN_PART_WORDS_RE) {
            accent.push(rgb);
        } else {
            main.push(rgb);
        }
    }
    let defaults_first = is_gun && main.is_empty() && !accent.is_empty();
    let mut found: Vec<Rgb> = Vec::new();
    for rgb in main.into_iter().chain(accent) {
        if !found.contains(&rgb) {
            found.push(rgb);
        }
    }
    let (d1, d2, d3) = archetype_defaults(archetype);
    if defaults_first {
        found.insert(0, d1);
    }
    (
        found.first().copied().unwrap_or(d1),
        found.get(1).copied().unwrap_or(d2),
        found.get(2).copied().unwrap_or(d3),
    )
}

fn digits_value(s: &str) -> Option<i64> {
    let mut v: i64 = 0;
    for c in s.chars() {
        v = v.checked_mul(10)?.checked_add(i64::from(c.to_digit(10)?))?;
    }
    Some(v)
}

fn extract_resolution(text: &str, category: &str, is_pixel_art: bool) -> i64 {
    if let Some(c) = re(r"\b(\d{2,4})\s*[xX×]\s*(\d{2,4})\b").captures(text)
        && let Some(v) = digits_value(&c[1])
    {
        return v.clamp(16, 2048);
    }
    if re(r"\b2k\b").is_match(text) {
        return 2048;
    }
    if re(r"\b1k\b").is_match(text) {
        return 1024;
    }
    for size in [2048, 1024, 512, 256, 128, 64, 32, 16] {
        if re(&format!(r"\b{size}\b")).is_match(text) {
            return size;
        }
    }
    if category == "sprite_2d" {
        return if is_pixel_art { 64 } else { 256 };
    }
    512
}

/// `str.strip()`
fn pystrip(s: &str) -> &str {
    s.trim_matches(|c: char| c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c))
}

fn extract_seed(prompt: &str, override_seed: Option<i64>) -> i64 {
    if let Some(s) = override_seed {
        return s & 0x7FFF_FFFF;
    }
    if let Some(c) = re(r"\bseed[:=\s]+(\d+)\b").captures(&prompt.to_lowercase()) {
        // int(...) & 0x7FFFFFFF keeps the low 31 bits even of a huge number
        let mut v: u64 = 0;
        for ch in c[1].chars() {
            v = v
                .wrapping_mul(10)
                .wrapping_add(u64::from(ch.to_digit(10).unwrap_or(0)));
        }
        return (v & 0x7FFF_FFFF) as i64;
    }
    let digest = Sha256::digest(pystrip(prompt).to_lowercase().as_bytes());
    (i64::from(u32::from_be_bytes([
        digest[0], digest[1], digest[2], digest[3],
    ]))) & 0x7FFF_FFFF
}

fn make_slug(prompt: &str, archetype: &str) -> String {
    const STOP: &[&str] = &[
        "a", "an", "the", "make", "create", "generate", "me", "for", "my", "game", "with", "and",
        "of", "in", "on", "to", "asset", "model", "3d", "2d", "texture", "sprite", "icon", "pbr",
        "glb", "png", "seamless", "tileable",
    ];
    let lower = prompt.to_lowercase();
    let num = re(r"^\d+(x\d+)?$");
    let kept: Vec<&str> = re(r"[a-z0-9]+")
        .find_iter(&lower)
        .map(|m| m.as_str())
        .filter(|w| !STOP.contains(w) && !num.is_match(w))
        .collect();
    let mut base = if kept.is_empty() {
        archetype.to_string()
    } else {
        kept.iter().take(4).copied().collect::<Vec<_>>().join("_")
    };
    if !base.contains(archetype)
        && [
            "pistol", "revolver", "shotgun", "smg", "rifle", "sniper", "zombie",
        ]
        .contains(&archetype)
    {
        base = format!("{base}_{archetype}");
    }
    let cut: String = base.chars().take(48).collect();
    let s = cut.trim_matches('_');
    if s.is_empty() {
        archetype.to_string()
    } else {
        s.to_string()
    }
}

fn match_list(patterns: Patterns, text: &str) -> Option<(&'static str, &'static str)> {
    let mut best = None;
    let mut best_len = 0;
    for (keywords, arch, tgt) in patterns {
        for kw in *keywords {
            if has_word(kw, text) && plen(kw) > best_len {
                best = Some((*arch, *tgt));
                best_len = plen(kw);
            }
        }
    }
    best
}

fn tuple(c: Rgb) -> Value {
    json!({"$tuple": [c.0, c.1, c.2]})
}

/// Port of `parse_prompt` (`generators/prompt_parser.py:400`).
pub fn parse_prompt(
    prompt: String,
    mode_override: Option<String>,
    resolution_override: Option<i64>,
    seed_override: Option<i64>,
    positive_prompt: Option<String>,
    negative_prompt: Option<String>,
) -> Result<serde_json::Value, String> {
    // `(positive_prompt or "")`: None reads as ""
    let positive_prompt = positive_prompt.unwrap_or_default();
    let negative_prompt = negative_prompt.unwrap_or_default();
    let pos_text = pystrip(&positive_prompt).to_lowercase();
    let neg_text = pystrip(&negative_prompt).to_lowercase();
    let text = pystrip(&format!("{} {pos_text}", pystrip(&prompt).to_lowercase())).to_string();

    let mut mods: Vec<&str> = Vec::new();
    for (kw, tag) in MODIFIER_KEYWORDS {
        if has_word(kw, &text) && !mods.contains(tag) {
            mods.push(tag);
        }
    }
    if !neg_text.is_empty() {
        let blocked: Vec<&str> = MODIFIER_KEYWORDS
            .iter()
            .filter(|(kw, _)| has_word(kw, &neg_text))
            .map(|(_, t)| *t)
            .collect();
        mods.retain(|m| !blocked.contains(m));
    }
    let is_pixel_art = mods.contains(&"pixel_art");

    let explicit_3d =
        re(r"\b(3d|glb|gltf|obj|mesh|model|low[- ]?poly|viewmodel|prop)\b").is_match(&text);
    let explicit_tex = re(
        r"\b(texture|pbr|material|seamless|tileable|wall|floor|ground|surface|albedo|normal map)\b",
    )
    .is_match(&text);
    let explicit_sprite =
        re(r"\b(2d|sprite|icon|hud|ui|reticle|crosshair|decal|pixel|badge|emblem|sheet|overlay)\b")
            .is_match(&text);

    let mut category = match mode_override.as_deref() {
        Some(m @ ("texture_2d" | "sprite_2d" | "model_3d")) => m.to_string(),
        _ => String::new(),
    };
    let m3d = match_list(MODEL_3D_PATTERNS, &text);
    let mtex = match_list(TEXTURE_2D_PATTERNS, &text);
    let mspr = match_list(SPRITE_2D_PATTERNS, &text);

    if category.is_empty() {
        category = if explicit_3d && !explicit_tex && !explicit_sprite {
            "model_3d"
        } else if explicit_tex && !explicit_3d {
            "texture_2d"
        } else if explicit_sprite && !explicit_3d {
            "sprite_2d"
        } else if m3d.is_some() && mtex.is_none() && mspr.is_none() {
            "model_3d"
        } else if mtex.is_some() && m3d.is_none() && mspr.is_none() {
            "texture_2d"
        } else if mspr.is_some() && m3d.is_none() && mtex.is_none() {
            "sprite_2d"
        } else if explicit_3d {
            "model_3d"
        } else if explicit_tex {
            "texture_2d"
        } else if explicit_sprite {
            "sprite_2d"
        } else if m3d.is_some() {
            "model_3d"
        } else if mtex.is_some() {
            "texture_2d"
        } else if mspr.is_some() {
            "sprite_2d"
        } else {
            "texture_2d"
        }
        .to_string();
    }

    let (archetype, target, surface_role);
    if category == "model_3d" {
        (archetype, target) = m3d.unwrap_or(("crate", "assets/models/props"));
        surface_role = "model";
    } else if category == "texture_2d" {
        let (a, t) = mtex.unwrap_or(("concrete", "assets/textures/walls"));
        archetype = a;
        if re(r"\b(floor|ground|road|pavement|deck|grate|dirt|grass|plank)\b").is_match(&text) {
            target = "assets/textures/floors";
            surface_role = "floor";
        } else {
            target = t;
            surface_role = "wall";
        }
    } else {
        category = "sprite_2d".into();
        (archetype, target) = mspr.unwrap_or(("shield_badge", "assets/sprites"));
        surface_role = "sprite";
    }

    let res = match resolution_override {
        Some(r) if r != 0 => r,
        _ => extract_resolution(&text, &category, is_pixel_art),
    };
    let seed = extract_seed(&prompt, seed_override);
    let (c1, c2, c3) = extract_colors(&text, archetype);
    let slug = make_slug(&prompt, archetype);

    Ok(json!({"$object": "AssetSpec", "attrs": {
        "prompt": pystrip(&prompt),
        "category": category,
        "archetype": archetype,
        "filename_slug": slug,
        "resolution": res,
        "seed": seed,
        "primary_color": tuple(c1),
        "secondary_color": tuple(c2),
        "accent_color": tuple(c3),
        "modifiers": mods,
        "combo_zombo_target": target,
        "pbr_maps": category == "texture_2d",
        "pixel_art": is_pixel_art,
        "surface_role": surface_role,
        "positive_prompt": pystrip(&positive_prompt),
        "negative_prompt": pystrip(&negative_prompt),
    }}))
}

// ---------------------------------------------------------------- colorsys

fn rgb_to_hsv(r: f64, g: f64, b: f64) -> (f64, f64, f64) {
    let maxc = r.max(g).max(b);
    let minc = r.min(g).min(b);
    let rangec = maxc - minc;
    let v = maxc;
    if minc == maxc {
        return (0.0, 0.0, v);
    }
    let s = rangec / maxc;
    let rc = (maxc - r) / rangec;
    let gc = (maxc - g) / rangec;
    let bc = (maxc - b) / rangec;
    let h = if r == maxc {
        bc - gc
    } else if g == maxc {
        2.0 + rc - bc
    } else {
        4.0 + gc - rc
    };
    (pymod(h / 6.0, 1.0), s, v)
}

fn hsv_to_rgb(h: f64, s: f64, v: f64) -> (f64, f64, f64) {
    if s == 0.0 {
        return (v, v, v);
    }
    let i = (h * 6.0).trunc();
    let f = h * 6.0 - i;
    let p = v * (1.0 - s);
    let q = v * (1.0 - s * f);
    let t = v * (1.0 - s * (1.0 - f));
    match pymod(i, 6.0) as i64 {
        0 => (v, t, p),
        1 => (q, v, p),
        2 => (p, v, t),
        3 => (p, q, v),
        4 => (t, p, v),
        _ => (v, p, q),
    }
}

/// Python's float `%` (result has the sign of the divisor).
fn pymod(a: f64, b: f64) -> f64 {
    let m = a % b;
    if m != 0.0 && (m < 0.0) != (b < 0.0) {
        m + b
    } else {
        m
    }
}

/// `[max(0.0, min(1.0, c / 255.0)) for c in rgb]` then `r, g, b = ...`, with Python's errors.
fn as_rgb(v: Option<&Value>, name: &str) -> Result<(f64, f64, f64), String> {
    let v =
        v.ok_or_else(|| format!("AttributeError: 'AssetSpec' object has no attribute '{name}'"))?;
    let items: Vec<f64> = match v.get("$tuple").unwrap_or(v) {
        Value::Array(arr) => {
            let mut out = Vec::with_capacity(arr.len());
            for x in arr {
                out.push(match x {
                    Value::Number(n) => n.as_f64().unwrap_or(0.0),
                    Value::Bool(b) => f64::from(u8::from(*b)),
                    _ => return Err("TypeError: unsupported operand type(s) for /".into()),
                });
            }
            out
        }
        Value::Object(o) if !o.is_empty() => {
            return Err("TypeError: unsupported operand type(s) for /: 'str' and 'float'".into());
        }
        Value::String(t) if !t.is_empty() => {
            return Err("TypeError: unsupported operand type(s) for /: 'str' and 'float'".into());
        }
        Value::Object(_) | Value::String(_) => Vec::new(),
        _ => return Err("TypeError: object is not iterable".into()),
    };
    if items.len() < 3 {
        return Err(format!(
            "ValueError: not enough values to unpack (expected 3, got {})",
            items.len()
        ));
    }
    if items.len() > 3 {
        return Err("ValueError: too many values to unpack (expected 3)".into());
    }
    Ok((items[0], items[1], items[2]))
}

/// `int(spec.seed)`
fn py_int(v: Option<&Value>) -> Result<i64, String> {
    match v {
        None => Err("AttributeError: 'AssetSpec' object has no attribute 'seed'".into()),
        Some(Value::Number(n)) => n
            .as_i64()
            .or_else(|| n.as_u64().map(|u| u as i64))
            .or_else(|| {
                n.as_f64()
                    .filter(|f| f.is_finite())
                    .map(|f| f.trunc() as i64)
            })
            .ok_or_else(|| "ValueError: cannot convert float to integer".into()),
        Some(Value::Bool(b)) => Ok(i64::from(*b)),
        Some(Value::String(t)) => t
            .trim()
            .replace('_', "")
            .parse::<i64>()
            .map_err(|_| format!("ValueError: invalid literal for int() with base 10: '{t}'")),
        Some(_) => Err(
            "TypeError: int() argument must be a string, a bytes-like object or a real number"
                .into(),
        ),
    }
}

/// Port of `seed_varied_spec` (`generators/prompt_parser.py:531`).
pub fn seed_varied_spec(spec: serde_json::Value) -> Result<serde_json::Value, String> {
    let attrs: &Map<String, Value> = match (
        spec.get("$object"),
        spec.get("attrs").and_then(Value::as_object),
    ) {
        (Some(_), Some(a)) => a,
        _ => {
            let kind = match &spec {
                Value::Object(_) => "dict",
                Value::Array(_) => "list",
                Value::String(_) => "str",
                Value::Bool(_) => "bool",
                Value::Null => "NoneType",
                Value::Number(n) if n.is_f64() => "float",
                Value::Number(_) => "int",
            };
            return Err(format!(
                "AttributeError: '{kind}' object has no attribute 'seed'"
            ));
        }
    };
    let seed = py_int(attrs.get("seed"))?;
    let mut rng = Generator::default_rng(u128::from(
        (seed.wrapping_mul(2_654_435_761) as u64) & 0xFFFF_FFFF,
    ));
    let mut vary = |rgb: (f64, f64, f64), hue: f64, sat: f64, val: f64| -> Value {
        let c = |x: f64| (x / 255.0).clamp(0.0, 1.0);
        let (h, s, v) = rgb_to_hsv(c(rgb.0), c(rgb.1), c(rgb.2));
        let h = pymod(h + rng.uniform(-hue, hue), 1.0);
        let s = (s * (1.0 + rng.uniform(-sat, sat))).clamp(0.0, 1.0);
        let v = (v * (1.0 + rng.uniform(-val, val))).clamp(0.03, 1.0);
        let (r, g, b) = hsv_to_rgb(h, s, v);
        let q = |x: f64| (x * 255.0).round_ties_even() as i64;
        json!({"$tuple": [q(r), q(g), q(b)]})
    };
    let p = vary(
        as_rgb(attrs.get("primary_color"), "primary_color")?,
        0.035,
        0.12,
        0.12,
    );
    let s2 = vary(
        as_rgb(attrs.get("secondary_color"), "secondary_color")?,
        0.035,
        0.12,
        0.12,
    );
    let a = vary(
        as_rgb(attrs.get("accent_color"), "accent_color")?,
        0.02,
        0.08,
        0.08,
    );
    let mut out = attrs.clone();
    out.insert("primary_color".into(), p);
    out.insert("secondary_color".into(), s2);
    out.insert("accent_color".into(), a);
    Ok(json!({"$object": "AssetSpec", "attrs": out}))
}

/// Port of `seed_scale_jitter` (`generators/prompt_parser.py:556`).
pub fn seed_scale_jitter(seed: i64, archetype: String) -> Result<serde_json::Value, String> {
    let mut rng = Generator::default_rng(u128::from(
        (seed.wrapping_mul(40503).wrapping_add(17) as u64) & 0xFFFF_FFFF,
    ));
    let creatures = ["zombie", "soldier", "robot", "quadruped"];
    let amt = if GUNS.contains(&archetype.as_str()) {
        0.03
    } else if creatures.contains(&archetype.as_str()) {
        0.07
    } else {
        0.10
    };
    let x = 1.0 + rng.uniform(-amt, amt);
    let y = 1.0 + rng.uniform(-amt, amt);
    let z = 1.0 + rng.uniform(-amt, amt);
    Ok(json!({"$tuple": [x, y, z]}))
}
