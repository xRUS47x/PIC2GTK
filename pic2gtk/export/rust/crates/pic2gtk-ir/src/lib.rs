//! PIC2GTK R9-B CSS intermediate representation.
//!
//! Deterministic, Python-free, no regex/serde/runtime dependency.
//! Stores CSS paint declarations with their original numeric text, while
//! exposing independently editable background layers and synchronized geometry.
//! Native GTK 3.24 remains the sole authoritative rasterizer.
use std::error::Error;
use std::fmt;

pub const LEGACY_MAX_LAYERS: usize = 64;
pub const COMPACT_BUDGET: usize = 10;
pub const MAX_INPUT_BYTES: usize = 150_000;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum CssError {
    Empty,
    Unsafe,
    Syntax(String),
    Property(String),
    Value(String),
    LayerMismatch(String),
    Budget { count: usize, max: usize },
}
impl fmt::Display for CssError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Empty => write!(f, "No supported CSS declarations"),
            Self::Unsafe => write!(f, "Unsafe or unsupported CSS input"),
            Self::Syntax(e) => write!(f, "Invalid CSS syntax: {e}"),
            Self::Property(p) => write!(f, "Unsupported paint property: {p}"),
            Self::Value(v) => write!(f, "Invalid CSS value: {v}"),
            Self::LayerMismatch(v) => write!(f, "Gradient geometry mismatch: {v}"),
            Self::Budget {count, max} => write!(f, "Gradient budget exceeded: {count} > {max}"),
        }
    }
}
impl Error for CssError {}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ParseOptions {
    pub max_layers: usize,
}
impl Default for ParseOptions {
    fn default() -> Self { Self { max_layers: LEGACY_MAX_LAYERS } }
}
impl ParseOptions {
    pub fn compact() -> Self { Self { max_layers: COMPACT_BUDGET } }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LayerKind { Radial, Linear, RepeatingRadial, RepeatingLinear }

/// Typed numeric view; original textual tokens stay lossless until edited.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct RgbaColor { pub r:u8, pub g:u8, pub b:u8, pub a:f64 }
impl RgbaColor {
    pub fn parse(text:&str)->Option<Self> {
        let low=text.trim().to_ascii_lowercase();
        let (name, inner)=parse_color_function(&low)?;
        if name!="rgba" && name!="rgb" {return None}
        let t=inner.split(',').map(str::trim).collect::<Vec<_>>();
        if t.len()!=(if name=="rgb"{3}else{4}) {return None}
        let color=Self {
            r:t[0].parse().ok()?, g:t[1].parse().ok()?, b:t[2].parse().ok()?,
            a:if name=="rgba"{t[3].parse().ok()?}else{1.0},
        };
        if !color.a.is_finite() || !(0.0..=1.0).contains(&color.a) {return None}
        Some(color)
    }
    pub fn to_css(self)->String {
        format!("rgba({}, {}, {}, {})",self.r,self.g,self.b,format_float(self.a))
    }
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum GradientGeometry {
    LinearDegrees(f64),
    RadialEllipse {rx_percent:f64, ry_percent:f64, cx_percent:f64, cy_percent:f64},
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct GradientStop {
    /// Exact color expression, including rgba() and all original channel precision.
    pub color: String,
    /// Exact CSS stop position(s), including out-of-range and reversed stops.
    pub position: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CssLayer {
    pub kind: LayerKind,
    /// Full inner gradient argument list; lossless order, including GTK quirks.
    pub arguments: Vec<String>,
    /// Parsed stop view where recognized; may be fewer than arguments.
    pub stops: Vec<GradientStop>,
}
impl CssLayer {
    pub fn parse(text: &str) -> Result<Self, CssError> {
        let value = text.trim();
        let open = value.find('(').ok_or_else(|| CssError::Value("gradient open parenthesis".into()))?;
        let close = value.rfind(')').ok_or_else(|| CssError::Value("gradient closing parenthesis".into()))?;
        if close <= open || !value[close+1..].trim().is_empty() {
            return Err(CssError::Value("gradient trailing characters".into()));
        }
        let kind = match value[..open].trim().to_ascii_lowercase().as_str() {
            "radial-gradient" => LayerKind::Radial,
            "linear-gradient" => LayerKind::Linear,
            "repeating-radial-gradient" => LayerKind::RepeatingRadial,
            "repeating-linear-gradient" => LayerKind::RepeatingLinear,
            _ => return Err(CssError::Value("unsupported background layer".into())),
        };
        let arguments = split_top_level(&value[open+1..close], ',')?;
        if arguments.is_empty() { return Err(CssError::Value("empty gradient".into())); }
        let mut stops = Vec::new();
        for argument in &arguments {
            if let Some((color, position)) = split_color_stop(argument) {
                stops.push(GradientStop { color, position });
            }
        }
        Ok(Self { kind, arguments, stops })
    }
    /// Typed viewport-relative geometry, when supported by the R8 numeric model.
    /// Other legal GTK prelude syntaxes are retained untouched, not guessed.
    pub fn geometry(&self)->Option<GradientGeometry> {
        let prelude=self.arguments.first()?.trim();
        match self.kind {
            LayerKind::Linear|LayerKind::RepeatingLinear => {
                let degrees=prelude.strip_suffix("deg")?.trim().parse::<f64>().ok()?;
                if degrees.is_finite(){Some(GradientGeometry::LinearDegrees(degrees))}else{None}
            },
            LayerKind::Radial|LayerKind::RepeatingRadial => {
                let fields=prelude.split_whitespace().collect::<Vec<_>>();
                if fields.len()!=6 || fields[0]!="ellipse" || fields[3]!="at" {return None}
                let pct=|s:&str|->Option<f64>{let n=s.strip_suffix('%')?.parse::<f64>().ok()?;if n.is_finite(){Some(n)}else{None}};
                Some(GradientGeometry::RadialEllipse{
                    rx_percent:pct(fields[1])?,ry_percent:pct(fields[2])?,
                    cx_percent:pct(fields[4])?,cy_percent:pct(fields[5])?,
                })
            }
        }
    }
    /// Explicit geometry mutation: no implicit clipping or CSS stop reordering.
    pub fn set_geometry(&mut self, geometry:GradientGeometry)->Result<(),CssError> {
        let valid=matches!((self.kind,geometry),
            (LayerKind::Linear|LayerKind::RepeatingLinear,GradientGeometry::LinearDegrees(_)) |
            (LayerKind::Radial|LayerKind::RepeatingRadial,GradientGeometry::RadialEllipse{..}));
        if !valid {return Err(CssError::Value("incompatible gradient geometry".into()))}
        let new=match geometry {
            GradientGeometry::LinearDegrees(v) if v.is_finite() => format!("{}deg",format_float(v)),
            GradientGeometry::RadialEllipse{rx_percent,ry_percent,cx_percent,cy_percent}
                if [rx_percent,ry_percent,cx_percent,cy_percent].iter().all(|n|n.is_finite()) =>
                format!("ellipse {}% {}% at {}% {}%",format_float(rx_percent),format_float(ry_percent),format_float(cx_percent),format_float(cy_percent)),
            _=>return Err(CssError::Value("non-finite gradient geometry".into()))
        };
        if self.arguments.is_empty(){return Err(CssError::Value("empty gradient".into()))}
        self.arguments[0]=new;
        Ok(())
    }
    /// Change one explicitly parsed color stop. Position remains byte-for-byte.
    pub fn edit_rgba_stop(&mut self, stop_index:usize, color:RgbaColor)->Result<(),CssError> {
        if !color.a.is_finite() || !(0.0..=1.0).contains(&color.a) {return Err(CssError::Value("RGBA alpha".into()))}
        let argument_index=self.arguments.iter().enumerate().filter_map(|(i,a)|split_color_stop(a).map(|_|i)).nth(stop_index)
            .ok_or_else(||CssError::Value("stop index".into()))?;
        let (_,position)=split_color_stop(&self.arguments[argument_index]).unwrap();
        self.arguments[argument_index]=format!("{}{}",color.to_css(),if position.is_empty(){String::new()}else{format!(" {position}")});
        self.stops=self.arguments.iter().filter_map(|arg|split_color_stop(arg).map(|(color,position)|GradientStop{color,position})).collect();
        Ok(())
    }
    /// R9-E: update the underlying gradient arguments and parsed stop view
    /// atomically; changing `stops` alone does not affect the emitted CSS.
    pub fn edit_stop_position(&mut self,stop_index:usize,position:&str)->Result<(),CssError>{
        let index=self.arguments.iter().enumerate()
            .filter_map(|(i,a)|split_color_stop(a).map(|_|i)).nth(stop_index)
            .ok_or_else(||CssError::Value("stop index".into()))?;
        let (color,_)=split_color_stop(&self.arguments[index]).unwrap();
        let pos=position.trim();
        if pos.is_empty() || pos.contains(',') || pos.contains('(') || pos.contains(')') ||
            pos.contains(';') || pos.contains('{') || pos.contains('}') {
            return Err(CssError::Value("invalid color-stop position".into()));
        }
        self.arguments[index]=format!("{} {}",color,pos);
        self.stops=self.arguments.iter().filter_map(|arg|split_color_stop(arg)
            .map(|(color,position)|GradientStop{color,position})).collect();
        Ok(())
    }
    pub fn to_css(&self) -> String {
        let name = match self.kind {
            LayerKind::Radial => "radial-gradient",
            LayerKind::Linear => "linear-gradient",
            LayerKind::RepeatingRadial => "repeating-radial-gradient",
            LayerKind::RepeatingLinear => "repeating-linear-gradient",
        };
        format!("{}({})", name, self.arguments.join(", "))
    }
}

/// Find a leading color expression using nesting, not a comma-based split.
fn split_color_stop(argument: &str) -> Option<(String, String)> {
    let s = argument.trim();
    let lower = s.to_ascii_lowercase();
    let fn_prefix = ["rgba(", "rgb(", "hsla(", "hsl("].iter().find(|p| lower.starts_with(*p));
    if fn_prefix.is_some() {
        let mut depth: i32 = 0;
        for (idx, ch) in s.char_indices() {
            match ch {
                '(' => depth += 1,
                ')' => {
                    depth -= 1;
                    if depth == 0 {
                        return Some((s[..idx+1].to_string(), s[idx+1..].trim().to_string()));
                    }
                },
                _ => {},
            }
        }
        return None;
    }
    if s.starts_with('#') || lower.starts_with("transparent") {
        let end = s.find(char::is_whitespace).unwrap_or(s.len());
        return Some((s[..end].to_string(), s[end..].trim().to_string()));
    }
    None
}

/// Split commas or semicolons only at parenthesis depth 0. Never sort.
pub fn split_top_level(s: &str, delimiter: char) -> Result<Vec<String>, CssError> {
    let mut depth: i32 = 0;
    let mut start = 0;
    let mut values = Vec::new();
    for (pos, ch) in s.char_indices() {
        match ch {
            '(' => depth += 1,
            ')' => {
                depth -= 1;
                if depth < 0 { return Err(CssError::Syntax("unbalanced ')'".into())); }
            },
            c if c == delimiter && depth == 0 => {
                let part = s[start..pos].trim();
                if !part.is_empty() { values.push(part.to_string()); }
                start = pos + c.len_utf8();
            },
            _ => {},
        }
    }
    if depth != 0 { return Err(CssError::Syntax("unbalanced '('".into())); }
    let last = s[start..].trim();
    if !last.is_empty() { values.push(last.to_string()); }
    Ok(values)
}

fn strip_comments(input: &str) -> Result<String, CssError> {
    let mut out = String::with_capacity(input.len());
    let mut cursor = 0;
    let mut quote:Option<char>=None;
    while cursor<input.len() {
        let tail=&input[cursor..];
        if quote.is_none() && tail.starts_with("/*") {
            let end=tail[2..].find("*/").ok_or_else(||CssError::Syntax("unterminated CSS comment".into()))?;
            cursor+=end+4;continue;
        }
        let c=tail.chars().next().unwrap();
        if let Some(q)=quote {if c==q {quote=None}}
        else if c=='\'' || c=='"' {quote=Some(c)}
        out.push(c);cursor+=c.len_utf8();
    }
    if quote.is_some(){return Err(CssError::Syntax("unterminated CSS quote".into()))}
    Ok(out)
}

fn unsafe_css(s: &str) -> bool {
    let low = s.to_ascii_lowercase();
    let compact=low.chars().filter(|c|!c.is_ascii_whitespace()).collect::<String>();
    low.contains("@") || low.contains("-gtk-") || compact.contains("var(") ||
        compact.contains("expression(") || compact.contains("url(") || low.contains('\\') ||
        low.contains("/*") || low.contains("*/")
}

fn expand_hex_color(input: &str) -> String {
    // R8 style.py HEX.sub expands #RGB/#RRGGBB/#RRGGBBAA into rgba(...).
    let mut out = String::with_capacity(input.len());
    let mut i = 0;
    while i < input.len() {
        let ch = input.as_bytes()[i];
        if ch == b'#' {
            let start = i+1;
            let mut end = start;
            while end < input.len() && input.as_bytes()[end].is_ascii_hexdigit() { end += 1; }
            let count = end-start;
            if count == 3 || count == 6 || count == 8 {
                let digits = &input[start..end];
                let bytes = if count == 3 {
                    let mut v = Vec::new();
                    for x in digits.chars() {
                        v.push(u8::from_str_radix(&format!("{x}{x}"), 16).unwrap_or(0));
                    }
                    v.push(255);
                    v
                } else {
                    let mut v = (0..3).map(|n| u8::from_str_radix(&digits[n*2..n*2+2],16).unwrap_or(0)).collect::<Vec<_>>();
                    v.push(if count == 8 {u8::from_str_radix(&digits[6..8],16).unwrap_or(255)} else {255});
                    v
                };
                out.push_str(&format!("rgba({}, {}, {}, {:.4})", bytes[0], bytes[1], bytes[2], bytes[3] as f64 / 255.0));
                i = end;
                continue;
            }
        }
        // UTF-8 safety: jump by char length rather than splitting codepoints.
        let c = input[i..].chars().next().unwrap();
        out.push(c);
        i += c.len_utf8();
    }
    out
}

/// Beta 6.3.1: a deliberately bounded, typed background-size length view.
/// The original CSS token remains the source of truth for export/checkpoints.
/// Only percentage +/- pixels is admitted; evaluation depends on GTK allocation.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum BackgroundSizeLength {
    Pixels(f64),
    Percent(f64),
    Dynamic { percent: f64, pixel_offset: f64 },
}

fn bounded_decimal(text: &str, max: f64) -> Option<f64> {
    // Strict CSS decimal subset, no exponent, sign, identifiers or functions.
    if text.is_empty() || text.len() > 32 || !text.bytes().all(|c| c.is_ascii_digit() || c == b'.')
        || text.bytes().filter(|&c| c == b'.').count() > 1 || text.ends_with('.') { return None; }
    let value = text.parse::<f64>().ok()?;
    if value.is_finite() && (0.0..=max).contains(&value) { Some(value) } else { None }
}

impl BackgroundSizeLength {
    pub fn parse(token: &str) -> Option<Self> {
        if let Some(inner) = token.strip_prefix("calc(").and_then(|v| v.strip_suffix(')')) {
            if inner.len() > 96 { return None; }
            // GTK CSS requires spaces around binary + and -. No nested expressions.
            let fields: Vec<&str> = inner.split_ascii_whitespace().collect();
            if fields.len() != 3 { return None; }
            let percent = bounded_decimal(fields[0].strip_suffix('%')?, 1000.0)?;
            let px = bounded_decimal(fields[2].strip_suffix("px")?, 4096.0)?;
            let pixel_offset = match fields[1] { "+" => px, "-" => -px, _ => return None };
            return Some(Self::Dynamic { percent, pixel_offset });
        }
        // Preserve the legacy parser's simple numeric grammar and range.
        if !numeric_length(token, true) { return None; }
        if let Some(v) = token.strip_suffix("px") { Some(Self::Pixels(v.parse().ok()?)) }
        else { Some(Self::Percent(token.strip_suffix('%')?.parse().ok()?)) }
    }
}

/// Separate top-level whitespace, never the whitespace inside calc(...).
fn geometry_tokens(s: &str) -> Option<Vec<&str>> {
    let mut tokens = Vec::new();
    let mut depth = 0i32;
    let mut start = 0usize;
    for (i, c) in s.char_indices() {
        if c == '(' { depth += 1; }
        if c == ')' { depth -= 1; }
        if !(0..=1).contains(&depth) { return None; }
        if depth == 0 && c.is_whitespace() {
            if start < i { tokens.push(&s[start..i]); }
            start = i + c.len_utf8();
        }
    }
    if depth != 0 { return None; }
    if start < s.len() { tokens.push(&s[start..]); }
    Some(tokens)
}
fn size_pair(s: &str) -> Option<[BackgroundSizeLength; 2]> {
    let p = geometry_tokens(s)?;
    if p.len() != 2 { return None; }
    Some([BackgroundSizeLength::parse(p[0])?, BackgroundSizeLength::parse(p[1])?])
}
fn valid_pair(s: &str, size: bool) -> bool {
    if size { return size_pair(s).is_some(); }
    // Beta 7.2: positions resolve against the remaining space after sizing.
    size_pair(s).is_some()
}
fn numeric_length(v: &str, allow_negative: bool) -> bool {
    let (num, suffix) = if let Some(v) = v.strip_suffix("px") { (v,"px") }
        else if let Some(v) = v.strip_suffix('%') { (v,"%") }
        else {return false};
    let _ = suffix;
    if !allow_negative && num.starts_with('-') {return false;}
    if num.starts_with('+') || num.is_empty() {return false;}
    num.parse::<f64>().map(|x| x.is_finite() && !num.contains('e') && !num.contains('E')).unwrap_or(false)
}
fn named_color(name: &str) -> Option<(u8,u8,u8)> {
    match name {
        "aliceblue" => Some((240,248,255)),
        "antiquewhite" => Some((250,235,215)),
        "aqua" => Some((0,255,255)),
        "aquamarine" => Some((127,255,212)),
        "azure" => Some((240,255,255)),
        "beige" => Some((245,245,220)),
        "bisque" => Some((255,228,196)),
        "black" => Some((0,0,0)),
        "blanchedalmond" => Some((255,235,205)),
        "blue" => Some((0,0,255)),
        "blueviolet" => Some((138,43,226)),
        "brown" => Some((165,42,42)),
        "burlywood" => Some((222,184,135)),
        "cadetblue" => Some((95,158,160)),
        "chartreuse" => Some((127,255,0)),
        "chocolate" => Some((210,105,30)),
        "coral" => Some((255,127,80)),
        "cornflowerblue" => Some((100,149,237)),
        "cornsilk" => Some((255,248,220)),
        "crimson" => Some((220,20,60)),
        "cyan" => Some((0,255,255)),
        "darkblue" => Some((0,0,139)),
        "darkcyan" => Some((0,139,139)),
        "darkgoldenrod" => Some((184,134,11)),
        "darkgray" => Some((169,169,169)),
        "darkgreen" => Some((0,100,0)),
        "darkgrey" => Some((169,169,169)),
        "darkkhaki" => Some((189,183,107)),
        "darkmagenta" => Some((139,0,139)),
        "darkolivegreen" => Some((85,107,47)),
        "darkorange" => Some((255,140,0)),
        "darkorchid" => Some((153,50,204)),
        "darkred" => Some((139,0,0)),
        "darksalmon" => Some((233,150,122)),
        "darkseagreen" => Some((143,188,143)),
        "darkslateblue" => Some((72,61,139)),
        "darkslategray" => Some((47,79,79)),
        "darkslategrey" => Some((47,79,79)),
        "darkturquoise" => Some((0,206,209)),
        "darkviolet" => Some((148,0,211)),
        "deeppink" => Some((255,20,147)),
        "deepskyblue" => Some((0,191,255)),
        "dimgray" => Some((105,105,105)),
        "dimgrey" => Some((105,105,105)),
        "dodgerblue" => Some((30,144,255)),
        "firebrick" => Some((178,34,34)),
        "floralwhite" => Some((255,250,240)),
        "forestgreen" => Some((34,139,34)),
        "fuchsia" => Some((255,0,255)),
        "gainsboro" => Some((220,220,220)),
        "ghostwhite" => Some((248,248,255)),
        "gold" => Some((255,215,0)),
        "goldenrod" => Some((218,165,32)),
        "gray" => Some((128,128,128)),
        "green" => Some((0,128,0)),
        "greenyellow" => Some((173,255,47)),
        "grey" => Some((128,128,128)),
        "honeydew" => Some((240,255,240)),
        "hotpink" => Some((255,105,180)),
        "indianred" => Some((205,92,92)),
        "indigo" => Some((75,0,130)),
        "ivory" => Some((255,255,240)),
        "khaki" => Some((240,230,140)),
        "lavender" => Some((230,230,250)),
        "lavenderblush" => Some((255,240,245)),
        "lawngreen" => Some((124,252,0)),
        "lemonchiffon" => Some((255,250,205)),
        "lightblue" => Some((173,216,230)),
        "lightcoral" => Some((240,128,128)),
        "lightcyan" => Some((224,255,255)),
        "lightgoldenrodyellow" => Some((250,250,210)),
        "lightgray" => Some((211,211,211)),
        "lightgreen" => Some((144,238,144)),
        "lightgrey" => Some((211,211,211)),
        "lightpink" => Some((255,182,193)),
        "lightsalmon" => Some((255,160,122)),
        "lightseagreen" => Some((32,178,170)),
        "lightskyblue" => Some((135,206,250)),
        "lightslategray" => Some((119,136,153)),
        "lightslategrey" => Some((119,136,153)),
        "lightsteelblue" => Some((176,196,222)),
        "lightyellow" => Some((255,255,224)),
        "lime" => Some((0,255,0)),
        "limegreen" => Some((50,205,50)),
        "linen" => Some((250,240,230)),
        "magenta" => Some((255,0,255)),
        "maroon" => Some((128,0,0)),
        "mediumaquamarine" => Some((102,205,170)),
        "mediumblue" => Some((0,0,205)),
        "mediumorchid" => Some((186,85,211)),
        "mediumpurple" => Some((147,112,219)),
        "mediumseagreen" => Some((60,179,113)),
        "mediumslateblue" => Some((123,104,238)),
        "mediumspringgreen" => Some((0,250,154)),
        "mediumturquoise" => Some((72,209,204)),
        "mediumvioletred" => Some((199,21,133)),
        "midnightblue" => Some((25,25,112)),
        "mintcream" => Some((245,255,250)),
        "mistyrose" => Some((255,228,225)),
        "moccasin" => Some((255,228,181)),
        "navajowhite" => Some((255,222,173)),
        "navy" => Some((0,0,128)),
        "oldlace" => Some((253,245,230)),
        "olive" => Some((128,128,0)),
        "olivedrab" => Some((107,142,35)),
        "orange" => Some((255,165,0)),
        "orangered" => Some((255,69,0)),
        "orchid" => Some((218,112,214)),
        "palegoldenrod" => Some((238,232,170)),
        "palegreen" => Some((152,251,152)),
        "paleturquoise" => Some((175,238,238)),
        "palevioletred" => Some((219,112,147)),
        "papayawhip" => Some((255,239,213)),
        "peachpuff" => Some((255,218,185)),
        "peru" => Some((205,133,63)),
        "pink" => Some((255,192,203)),
        "plum" => Some((221,160,221)),
        "powderblue" => Some((176,224,230)),
        "purple" => Some((128,0,128)),
        "rebeccapurple" => Some((102,51,153)),
        "red" => Some((255,0,0)),
        "rosybrown" => Some((188,143,143)),
        "royalblue" => Some((65,105,225)),
        "saddlebrown" => Some((139,69,19)),
        "salmon" => Some((250,128,114)),
        "sandybrown" => Some((244,164,96)),
        "seagreen" => Some((46,139,87)),
        "seashell" => Some((255,245,238)),
        "sienna" => Some((160,82,45)),
        "silver" => Some((192,192,192)),
        "skyblue" => Some((135,206,235)),
        "slateblue" => Some((106,90,205)),
        "slategray" => Some((112,128,144)),
        "slategrey" => Some((112,128,144)),
        "snow" => Some((255,250,250)),
        "springgreen" => Some((0,255,127)),
        "steelblue" => Some((70,130,180)),
        "tan" => Some((210,180,140)),
        "teal" => Some((0,128,128)),
        "thistle" => Some((216,191,216)),
        "tomato" => Some((255,99,71)),
        "turquoise" => Some((64,224,208)),
        "violet" => Some((238,130,238)),
        "wheat" => Some((245,222,179)),
        "white" => Some((255,255,255)),
        "whitesmoke" => Some((245,245,245)),
        "yellow" => Some((255,255,0)),
        "yellowgreen" => Some((154,205,50)),
        _ => None,
    }
}

fn normalize_single_border_color(s: &str) -> Result<String, CssError> {
    let value = s.trim().to_ascii_lowercase();
    if value == "transparent" {return Ok(value)}
    if value.starts_with('#') {
        let digits = &value[1..];
        if ![3,4,6,8].contains(&digits.len()) || !digits.bytes().all(|b|b.is_ascii_hexdigit()) {
            return Err(CssError::Value("border-color".into()));
        }
        let mut d = digits.to_string();
        if d.len() == 3 || d.len() == 4 {
            d = d.chars().map(|x| format!("{x}{x}")).collect::<Vec<_>>().join("");
        }
        if d.len() == 6 {d.push_str("ff")}
        let c = (0..4).map(|n| u8::from_str_radix(&d[n*2..n*2+2],16).unwrap_or(0)).collect::<Vec<_>>();
        return Ok(format!("rgba({}, {}, {}, {})",c[0],c[1],c[2],format_border_alpha(c[3] as f64/255.0)));
    }
    if let Some((func, args)) = parse_color_function(&value) {
        if func != "rgb" && func != "rgba" {return Err(CssError::Value("border-color".into()))}
        let tokens = args.split(',').map(|s|s.trim()).collect::<Vec<_>>();
        if tokens.len() != (if func == "rgba" {4} else {3}) {return Err(CssError::Value("border-color".into()))}
        let mut channels = Vec::new();
        for x in &tokens[..3] {
            let n = x.parse::<u16>().map_err(|_|CssError::Value("border-color".into()))?;
            if n > 255 {return Err(CssError::Value("border-color".into()))}
            channels.push(n);
        }
        let alpha = if func == "rgba" {tokens[3].parse::<f64>().map_err(|_| CssError::Value("border-color".into()))?} else {1.0};
        if !alpha.is_finite() || !(0.0..=1.0).contains(&alpha) {return Err(CssError::Value("border-color".into()))}
        return Ok(format!("rgba({}, {}, {}, {})", channels[0], channels[1], channels[2], format_border_alpha(alpha)));
    }
    if let Some((r,g,b))=named_color(&value) {return Ok(format!("rgba({r}, {g}, {b}, 1)"))}
    Err(CssError::Value("border-color".into()))
}
/// Parse CSS 1/2/3/4-value color shorthand without splitting function arguments.
fn border_color_tokens(s: &str) -> Result<Vec<String>, CssError> {
    if !balanced_parentheses(s) { return Err(CssError::Value("border-color".into())); }
    let mut tokens = Vec::new();
    let mut depth = 0i32;
    let mut start = 0;
    for (i,c) in s.char_indices() {
        if c == '(' { depth += 1; }
        if c == ')' { depth -= 1; }
        if depth == 0 && c.is_whitespace() {
            if start < i { tokens.push(s[start..i].to_string()); }
            start = i+c.len_utf8();
        }
    }
    if start < s.len() { tokens.push(s[start..].to_string()); }
    if !(1..=4).contains(&tokens.len()) { return Err(CssError::Value("border-color".into())); }
    tokens.iter().map(|t|normalize_single_border_color(t)).collect()
}
/// Top, right, bottom, left. Keep textual alpha precision and compact equal sides.
fn expand_border_colors(s:&str)->Result<[String;4],CssError>{
    let t=border_color_tokens(s)?;
    let indices=match t.len(){1=>[0,0,0,0],2=>[0,1,0,1],3=>[0,1,2,1],_=>[0,1,2,3]};
    Ok(indices.map(|i|t[i].clone()))
}
fn compact_border_colors(t:&[String;4])->String{
    let n=if t.iter().all(|c|c==&t[0]){1}else if t[0]==t[2]&&t[1]==t[3]{2}else if t[1]==t[3]{3}else{4};
    t[..n].join(" ")
}
fn normalize_border_color(s:&str)->Result<String,CssError>{Ok(compact_border_colors(&expand_border_colors(s)?))}
fn side_color_index(key:&str)->Option<usize>{["border-top-color","border-right-color","border-bottom-color","border-left-color"].iter().position(|k|*k==key)}

fn parse_color_function(s: &str) -> Option<(&str, &str)> {
    let (name, args) = s.split_once('(')?;
    Some((name.trim(), args.strip_suffix(')')?))
}
/// R8's Python ":g" uses six significant decimal digits for border alpha.
fn format_border_alpha(x:f64)->String {
    if x==0.0 {return "0".into()}
    let decimals=(5i32-(x.abs().log10().floor() as i32)).clamp(0,12) as usize;
    let value=format!("{:.*}",decimals,x);
    value.trim_end_matches('0').trim_end_matches('.').to_string()
}
fn format_float(x:f64) -> String {
    let value = format!("{:.9}",x);
    value.trim_end_matches('0').trim_end_matches('.').to_string()
}
fn normalize_border_shorthand(s: &str) -> Result<Vec<(String,String)>,CssError> {
    let value=s.trim();
    if value=="0" || value=="none" {
        return Ok(vec![("border-width".into(),"0px".into()),("border-style".into(),"none".into()),("border-color".into(),"transparent".into())]);
    }
    let width=value.split_whitespace().next().ok_or_else(||CssError::Value("border shorthand".into()))?;
    if !width.ends_with("px") || !numeric_length(width,false){return Err(CssError::Value("border shorthand".into()))}
    let tail=value[width.len()..].trim();
    let mut parts=tail.splitn(2,char::is_whitespace);
    let style=parts.next().unwrap_or("").to_ascii_lowercase();
    if !style.is_empty() && style!="solid" && style!="none" {return Err(CssError::Value("border shorthand".into()))}
    let color=match parts.next() {Some(c) if !c.trim().is_empty()=>normalize_single_border_color(c)?, _=>"transparent".into()};
    Ok(vec![("border-width".into(),width.into()),("border-style".into(),if style.is_empty(){"none".into()}else{style}),("border-color".into(),color)])
}
const PAINT_PROPS: &[&str] = &[
    "background-color", "background-image", "border-radius", "box-shadow", "background-clip",
    "border-width", "border-style", "border-color", "background-size", "background-position",
    "background-repeat", "background-origin",
];

const FIXED_PROPS: &[&str] = &[
    "-gtk-dpi",
    "-gtk-icon-effect",
    "-gtk-icon-palette",
    "-gtk-icon-shadow",
    "-gtk-icon-style",
    "-gtk-icon-transform",
    "-gtk-outline-bottom-left-radius",
    "-gtk-outline-bottom-right-radius",
    "-gtk-outline-top-left-radius",
    "-gtk-outline-top-right-radius",
    "-gtk-secondary-caret-color",
    "background-blend-mode",
    "border-image",
    "border-image-repeat",
    "border-image-slice",
    "border-image-source",
    "border-image-width",
    "caret-color",
    "color",
    "font",
    "font-family",
    "font-feature-settings",
    "font-size",
    "font-stretch",
    "font-style",
    "font-variant",
    "font-weight",
    "letter-spacing",
    "margin",
    "margin-bottom",
    "margin-left",
    "margin-right",
    "margin-top",
    "min-height",
    "min-width",
    "opacity",
    "outline",
    "outline-color",
    "outline-offset",
    "outline-style",
    "outline-width",
    "padding",
    "padding-bottom",
    "padding-left",
    "padding-right",
    "padding-top",
    "text-decoration",
    "text-decoration-color",
    "text-decoration-line",
    "text-decoration-style",
    "text-shadow",
];
const FIXED_MARKER: &str = "/* PIC2GTK-FIXED-PROPERTIES-V1 */";
fn fixed_group(k: &str) -> &str {
    for group in ["padding", "margin", "font", "outline", "border-image", "text-decoration"] {
        if k == group || k.strip_prefix(group).map_or(false, |s| s.starts_with('-')) {return group}
    }
    k
}
fn ordered_declarations(items: &mut [(String,String)]) {
    // Stable sort preserves cascade inside shorthand/longhand groups.
    items.sort_by(|a,b| fixed_group(&a.0).cmp(fixed_group(&b.0)));
}
fn fixed_value(key: &str, value: &str) -> Result<(), CssError> {
    if value.is_empty() || unsafe_css(value) || value.contains(';') || value.contains('{') || value.contains('}') || !balanced_parentheses(value) {
        return Err(CssError::Value(format!("unsafe fixed declaration: {key}")))
    }
    // Static, self-contained declaration values only. GTK validates actual syntax.
    // No quoted CSS escapes, resource loading, functions that add image layers,
    // or animation identifiers are accepted by the optimizer.
    let mut quote=None;
    for c in value.chars() {
        if let Some(q)=quote {if c==q {quote=None}}
        else if c=='\'' || c=='"' {quote=Some(c)}
        if c.is_control() && !c.is_ascii_whitespace() {return Err(CssError::Unsafe)}
    }
    if quote.is_some(){return Err(CssError::Value(format!("unbalanced quote: {key}")))}
    if (key=="border-image" || key=="border-image-source") && value!="none" {return Err(CssError::Value(format!("{key}: only none is supported; external or additional image layers are not optimized")))}
    let low=value.to_ascii_lowercase();
    if low.contains("gradient(") || low.contains("image(") || low.contains("image-set(") {return Err(CssError::Value(format!("unsupported fixed image function: {key}")))}
    Ok(())
}


#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CssStyle { declarations: Vec<(String,String)> }
impl CssStyle {
    pub fn parse(css: &str) -> Result<Self,CssError> {Self::parse_with(css,ParseOptions::default())}
    pub fn parse_compact(css: &str) -> Result<Self,CssError> {Self::parse_with(css,ParseOptions::compact())}
    pub fn parse_with(css: &str, options: ParseOptions) -> Result<Self,CssError> {
        let canonical = css.trim_start().starts_with("CSS-NODE {") || css.trim_start().starts_with("button.pic2gtk {");
        let marked = css.contains(FIXED_MARKER);
        if css.contains('\0') {return Err(CssError::Unsafe)}
        if let Some(start)=css.find('{') {
            if unsafe_css(&strip_comments(&css[..start])?) {return Err(CssError::Unsafe)}
        }
        let body = if let Some(start) = css.find('{') {
            let end = css[start+1..].find('}').ok_or_else(||CssError::Syntax("missing closing '}'".into()))? + start + 1;
            &css[start+1..end]
        } else {css};
        let body = strip_comments(body)?;
        if css.len() > MAX_INPUT_BYTES {return Err(CssError::Unsafe)}
        // Legacy canonical exports synthesize neutral layout and min sizes.
        // Explicit imported non-neutral declarations are kept; the marker
        // distinguishes new explicit min sizes from old generated dimensions.
        let parts=split_top_level(&body,';')?;
        let related=|k:&str| parts.iter().filter_map(|p|p.split_once(':')).any(|(q,_)|q.trim()!=k && fixed_group(q.trim())==k);
        let new_fixed = marked || !canonical || parts.iter().filter_map(|p|p.split_once(':')).any(|(k,v)|{
            let k=k.trim();let v=v.trim();FIXED_PROPS.contains(&k) && !matches!(k,"min-width"|"min-height") && !matches!((k,v),("padding"|"margin","0")|("outline"|"border-image","none"))
        });
        let mut style = Self {declarations:Vec::new()};
        let mut pending:[Option<String>;4]=[None,None,None,None];
        for part in &parts {
            let (key, value) = part.split_once(':').ok_or_else(||CssError::Syntax("declaration missing ':'".into()))?;
            let key = key.trim();
            let value = value.trim();
            if unsafe_css(value) || value.contains(';') || value.contains('{') || value.contains('}') {return Err(CssError::Unsafe)}
            if key == "border" {
                let shorthand = normalize_border_shorthand(value)?;
                pending=[None,None,None,None];
                if value == "0" || value == "none" {
                    if ["border-color","border-width","border-style"].iter().any(|k|style.get(k).is_some()) {
                        for (k,v) in shorthand {style.set(&k,&v)}
                    }
                } else {for (k,v) in shorthand {style.set(&k,&v)}}
                continue;
            }
            if let Some(i)=side_color_index(key){
                let color=normalize_single_border_color(value)?;
                if let Some(raw)=style.get("border-color"){
                    let mut sides=expand_border_colors(raw)?;sides[i]=color;
                    style.set("border-color",&compact_border_colors(&sides));
                }else{
                    pending[i]=Some(color);
                    if pending.iter().all(Option::is_some){
                        let sides=pending.clone().map(|c|c.unwrap());
                        style.set("border-color",&compact_border_colors(&sides));pending=[None,None,None,None];
                    }
                }
                continue;
            }
            if FIXED_PROPS.contains(&key) {
                // Canonical neutral defaults are not new optimization state.
                // Preserve neutral shorthand when a related longhand exists.
                if matches!(key,"min-width"|"min-height") && !new_fixed {continue;}
                if matches!((key,value),("padding"|"margin","0")|("outline"|"border-image","none")) && !related(key) {style.remove(key);continue;}
                fixed_value(key,value)?;
                style.remove(key);style.set(key,value);continue;
            }
            if !PAINT_PROPS.contains(&key) {return Err(CssError::Property(key.into()));}
            if value.is_empty() || value.contains('{') || value.contains('}') {return Err(CssError::Value(key.into()));}
            if !balanced_parentheses(value) {return Err(CssError::Syntax("unbalanced CSS functions".into()));}
            let mut v = if key=="border-color" {value.to_string()} else {expand_hex_color(value)};
            match key {
                "background-clip"|"background-origin" if !["border-box","padding-box","content-box"].contains(&v.as_str()) => return Err(CssError::Value(key.into())),
                "background-size"|"background-position" => {
                    let layers = split_top_level(&v, ',')?;
                    if layers.is_empty() || layers.len()>LEGACY_MAX_LAYERS || !layers.iter().all(|p|valid_pair(p, key=="background-size")) || layers.len()!=v.split(',').count() {return Err(CssError::Value(key.into()))}
                },
                "background-repeat" => {
                    let layers = split_top_level(&v, ',')?;
                    if layers.is_empty() || layers.len()>LEGACY_MAX_LAYERS || !layers.iter().all(|x|x=="no-repeat") {return Err(CssError::Value(key.into()))}
                },
                "border-style" if v!="solid" && v!="none" =>return Err(CssError::Value(key.into())),
                "border-width" if v.split_whitespace().count()==0 || v.split_whitespace().count()>4 || !v.split_whitespace().all(|x|x.ends_with("px") && numeric_length(x,false))=>return Err(CssError::Value(key.into())),
                "border-color"=>{v=normalize_border_color(&v)?;pending=[None,None,None,None];},
                _ => {},
            }
            style.set(key,&v);
        }
        if pending.iter().any(Option::is_some){return Err(CssError::Value("partial border side colors require explicit base color".into()));}
        for (k,v) in [("padding","0"),("margin","0"),("outline","none"),("border-image","none")] {
            if related(k) && style.get(k).is_none() {
                style.declarations.insert(0,(k.into(),v.into()));
            }
        }
        if style.declarations.is_empty() {return Err(CssError::Empty)}
        // One fixed shorthand group must remain in source order. The active
        // typed model remains unchanged; checkpoint encoding uses these entries.
        style.validate(options.max_layers)?;
        Ok(style)
    }
    /// Parsed length view for clients; do not rewrite or resolve against a fixed canvas.
    pub fn background_size_pairs(&self) -> Result<Option<Vec<[BackgroundSizeLength;2]>>,CssError> {
        let Some(raw)=self.get("background-size") else { return Ok(None); };
        let values=split_top_level(raw, ',')?;
        if values.is_empty() || values.len()!=raw.split(',').count() { return Err(CssError::Value("background-size".into())); }
        let pairs=values.iter().map(|p|size_pair(p).ok_or_else(||CssError::Value("background-size".into()))).collect::<Result<Vec<_>,_>>()?;
        Ok(Some(pairs))
    }
    /// A dynamic segment is coupled to its fixed neighbours. Do not expose
    /// ordinary independent percentage backdrop axes for this model.
    pub fn has_dynamic_background_size(&self) -> bool {
        ["background-size","background-position","background-image"].iter().any(|k| self.get(k).map_or(false, |v| v.contains("calc(")))
    }
    pub fn get(&self, key:&str)->Option<&str> {self.declarations.iter().find(|(k,_)|k==key).map(|(_,v)|v.as_str())}
    pub fn set(&mut self, key:&str, value:&str) {
        if let Some((_,v)) = self.declarations.iter_mut().find(|(k,_)|k==key) { *v=value.to_string(); }
        else { self.declarations.push((key.to_string(),value.to_string())); }
    }
    pub fn remove(&mut self,key:&str) {self.declarations.retain(|(k,_)|k!=key)}
    pub fn declarations(&self)->&[(String,String)] {&self.declarations}
    pub fn key(&self)->Vec<(String,String)> {
        self.ordered_refs().into_iter().cloned().collect()
    }
    pub fn ordered_refs(&self)->Vec<&(String,String)> {
        let mut refs:Vec<_>=self.declarations.iter().collect();
        refs.sort_by(|a,b|fixed_group(&a.0).cmp(fixed_group(&b.0)));refs
    }
    /// The stored shorthand is the only source of truth. No parallel side state.
    pub fn border_colors(&self)->Result<Option<[RgbaColor;4]>,CssError>{
        let Some(raw)=self.get("border-color") else {return Ok(None)};
        let sides=expand_border_colors(raw)?;
        let mut out=[RgbaColor{r:0,g:0,b:0,a:0.0};4];
        for (i,c) in sides.iter().enumerate(){if c!="transparent"{out[i]=RgbaColor::parse(c).ok_or_else(||CssError::Value("border-color".into()))?;}}
        Ok(Some(out))
    }
    /// Widths in the same CSS side order; no implicit widths or styles.
    pub fn border_widths(&self)->Option<[f64;4]>{
        let t=self.get("border-width")?.split_whitespace().map(|x|x.strip_suffix("px")?.parse::<f64>().ok()).collect::<Option<Vec<_>>>()?;
        if !(1..=4).contains(&t.len()) || t.iter().any(|v|!v.is_finite()||*v<0.0){return None}
        let indices=match t.len(){1=>[0,0,0,0],2=>[0,1,0,1],3=>[0,1,2,1],_=>[0,1,2,3]};Some(indices.map(|i|t[i]))
    }
    /// Update one side atomically, retaining untouched textual color values.
    pub fn set_border_side(&mut self,side:usize,color:RgbaColor,max:usize)->Result<(),CssError>{
        if side>=4 || !color.a.is_finite() || !(0.0..=1.0).contains(&color.a){return Err(CssError::Value("border side".into()))}
        let mut sides=expand_border_colors(self.get("border-color").ok_or_else(||CssError::Value("border-color".into()))?)?;
        sides[side]=normalize_single_border_color(&color.to_css())?;
        let mut draft=self.clone();draft.set("border-color",&compact_border_colors(&sides));draft.validate(max)?;*self=draft;Ok(())
    }
    pub fn layers(&self)->Result<Vec<CssLayer>,CssError> {
        match self.get("background-image") {
            None|Some("none")|Some("")=> Ok(Vec::new()),
            Some(s)=>split_top_level(s,',')?.iter().map(|x|CssLayer::parse(x)).collect(),
        }
    }
    pub fn layer_count(&self)->Result<usize,CssError> {Ok(self.layers()?.len())}
    pub fn validate(&self,max_layers:usize)->Result<(),CssError> {
        if max_layers==0 || max_layers>LEGACY_MAX_LAYERS {return Err(CssError::Value("invalid gradient budget".into()))}
        for (key,value) in &self.declarations {
            if FIXED_PROPS.contains(&key.as_str()) {fixed_value(key,value)?;continue;}
            if !PAINT_PROPS.contains(&key.as_str()) || value.is_empty() || unsafe_css(value) ||
                value.contains('{') || value.contains('}') || !balanced_parentheses(value) {
                return Err(CssError::Value(format!("unsafe or unsupported declaration: {key}")));
            }
        }
        if let Some(c)=self.get("border-color"){normalize_border_color(c)?;}
        let n=self.layer_count()?;
        if n>max_layers {return Err(CssError::Budget {count:n,max:max_layers})}
        if self.get("background-size").is_some() || self.get("background-position").is_some() {
            if self.get("background-size").is_none() || self.get("background-position").is_none() || n==0 {
                return Err(CssError::LayerMismatch("size and position must both exist for nonempty image".into()));
            }
            for key in ["background-size","background-position"] {
                let values=split_top_level(self.get(key).unwrap(),',')?;
                if values.len()!=n {return Err(CssError::LayerMismatch(format!("{key}: {} != {n}",values.len())));}
                // set() is used by mutators and checkpoint reconstruction. Validate
                // tokens again, not just list length, before admitting/exporting.
                if values.len()!=self.get(key).unwrap().split(',').count() || !values.iter().all(|p|valid_pair(p,key=="background-size")) {
                    return Err(CssError::Value(key.into()));
                }
            }
        }
        if let Some(s)=self.get("background-repeat") {
            let values=split_top_level(s,',')?;
            if values.len()!=n {return Err(CssError::LayerMismatch("background-repeat count".into()))}
            if values.len()!=s.split(',').count() || !values.iter().all(|v|v=="no-repeat") {
                return Err(CssError::Value("background-repeat".into()));
            }
        }
        Ok(())
    }
    /// Replace a gradient without changing its position in the stack or its geometry.
    pub fn replace_layer(&mut self,idx:usize,new_layer:&CssLayer,max:usize)->Result<(),CssError> {
        let mut layers=self.layers()?;
        if idx>=layers.len(){return Err(CssError::Value("layer index".into()))}
        layers[idx]=new_layer.clone();
        let mut draft=self.clone(); draft.set("background-image",&layers.iter().map(CssLayer::to_css).collect::<Vec<_>>().join(", "));
        draft.validate(max)?; *self=draft; Ok(())
    }
    /// Remove layer and matching geometry atomically. Preserve no phantom lists.
    pub fn remove_layer(&mut self, idx:usize, max:usize)->Result<(),CssError> {
        // A caller can use set() to stage unvalidated declarations. Never panic
        // on a misaligned list when removing a layer from such a draft.
        self.validate(LEGACY_MAX_LAYERS)?;
        let mut layers=self.layers()?;
        if idx>=layers.len(){return Err(CssError::Value("layer index".into()))}
        layers.remove(idx);
        let mut draft=self.clone();
        draft.set("background-image", if layers.is_empty(){"none"} else {""});
        if !layers.is_empty() { draft.set("background-image",&layers.iter().map(CssLayer::to_css).collect::<Vec<_>>().join(", ")); }
        for key in ["background-size","background-position","background-repeat"] {
            if let Some(value)=self.get(key) {
                let mut parts=split_top_level(value,',')?;
                parts.remove(idx);
                if parts.is_empty(){draft.remove(key)}else{draft.set(key,&parts.join(", "))}
            }
        }
        draft.validate(max)?; *self=draft; Ok(())
    }
    /// Add a gradient and consistent geometry, or reject when over budget.
    pub fn insert_layer(&mut self,idx:usize,new_layer:&CssLayer,max:usize)->Result<(),CssError> {
        self.validate(LEGACY_MAX_LAYERS)?;
        let mut layers=self.layers()?;
        if idx>layers.len(){return Err(CssError::Value("layer index".into()))}
        layers.insert(idx,new_layer.clone());
        let mut draft=self.clone();draft.set("background-image",&layers.iter().map(CssLayer::to_css).collect::<Vec<_>>().join(", "));
        for (key,default) in [("background-size","100% 100%"),("background-position","50% 50%"),("background-repeat","no-repeat")] {
            if let Some(value)=self.get(key) {
                let mut parts=split_top_level(value,',')?;
                parts.insert(idx,default.to_string());
                draft.set(key,&parts.join(", "));
            }
        }
        draft.validate(max)?;*self=draft;Ok(())
    }
    pub fn family(&self)->Result<String,CssError> {
        let layers=self.layers()?;
        let positioned=self.get("background-size").is_some();
        if positioned {
            let sizes=self.get("background-size").unwrap_or("");
            let positions=self.get("background-position").unwrap_or("");
            let relative= !format!("{sizes} {positions}").contains("px");
            return Ok(format!("strips_{}l{}",if relative {"relative_"}else{""},layers.len()));
        }
        let r=layers.iter().filter(|x|matches!(x.kind,LayerKind::Radial|LayerKind::RepeatingRadial)).count();
        let l=layers.iter().filter(|x|matches!(x.kind,LayerKind::Linear|LayerKind::RepeatingLinear)).count();
        let shadows=match self.get("box-shadow") {None|Some("none")|Some("")=>0,Some(x)=>split_top_level(x,',')?.len()};
        Ok(format!("r{r}_l{l}_s{shadows}"))
    }
    pub fn scale_reliability_hint(&self)->&'static str {
        if self.has_dynamic_background_size() {return "dynamic_segment_geometry_unverified";}
        if let Some(size)=self.get("background-size") {
            if format!("{} {}",size,self.get("background-position").unwrap_or("")).contains("px") {return "not_reliably_scalable"}
        }
        "unverified"
    }
    pub fn export(&self,selector:&str,size:Option<(usize,usize)>)->Result<String,CssError> {
        if selector.is_empty() || selector.contains('{') || selector.contains('}') || selector.contains(';') {return Err(CssError::Value("selector".into()))}
        self.validate(LEGACY_MAX_LAYERS)?;
        let mut items:Vec<(String,String)> = vec![
            ("background-color".into(),"transparent".into()),
            ("background-image".into(),"none".into()),
            ("border".into(),"0".into()),
            ("border-image".into(),"none".into()),
            ("border-radius".into(),"0".into()),
            ("box-shadow".into(),"none".into()),
            ("margin".into(),"0".into()),
            ("outline".into(),"none".into()),
            ("padding".into(),"0".into()),
        ];
        for (k,v) in &self.declarations {
            if let Some((_,old))=items.iter_mut().find(|(key,_)|key==k) {*old=v.clone();}
            else {items.push((k.clone(),v.clone()))}
        }
        let fixed=self.declarations.iter().any(|(k,_)|FIXED_PROPS.contains(&k.as_str()));
        // A shorthand present in the input must follow or precede longhands
        // exactly as supplied, not inherit the position of a reset default.
        if fixed {
            for k in ["padding","margin","outline","border-image"] {
                if self.get(k).is_some(){items.retain(|(n,_)|n!=k);}
            }
            // Rebuild fixed groups in original declaration order.
            items.retain(|(k,_)|!FIXED_PROPS.contains(&k.as_str()) || self.get(k).is_none());
            items.extend(self.declarations.iter().filter(|(k,_)|FIXED_PROPS.contains(&k.as_str())).cloned());
        }
        if let Some((width,height))=size {
            if width==0||height==0{return Err(CssError::Value("render size".into()))}
            // Fixed-size exports must not synthesize min-size fields: the
            // Cairo canvas has separate dimensions, and actual widget minima
            // belong to the imported declaration set.
            if !fixed {items.push(("min-height".into(),format!("{height}px")));items.push(("min-width".into(),format!("{width}px")));}
        }
        ordered_declarations(&mut items);
        let mut lines=vec![format!("{selector} {{")];
        if fixed {lines.push(format!("    {FIXED_MARKER}"));}
        for (k,v) in &items {
            if (k=="background-image"||k=="box-shadow") && v.trim()!="none" {
                lines.push(format!("    {k}:"));
                lines.push(format!("{};",pretty_value(k,v)?));
            } else if FIXED_PROPS.contains(&k.as_str()) {lines.push(format!("    {k}: {v};"));} else {lines.push(format!("    {k}: {};",pretty_value(k,v)?));}
        }
        lines.push("}".into());lines.push(String::new());
        Ok(lines.join("\n"))
    }
}

fn balanced_parentheses(s:&str)->bool {
    let mut depth=0i32;
    for ch in s.chars(){if ch=='(' {depth+=1} else if ch==')' {depth-=1;if depth<0{return false}}}
    depth==0
}
fn readable_colors(input:&str)->String {
    let mut out=String::new();let mut i=0;
    while i<input.len(){
        let frag=&input[i..];let low=frag.to_ascii_lowercase();
        let is_rgb=low.starts_with("rgba(")||low.starts_with("rgb(");
        if is_rgb {
            if let Some(end)=frag.find(')') {
                if let Some((name, args))=frag[..end+1].split_once('(') {
                    out.push_str(name);out.push('(');
                    out.push_str(&args[..args.len()-1].split(',').map(|v|v.trim()).collect::<Vec<_>>().join(", "));
                    out.push(')');i+=end+1;continue;
                }
            }
        }
        let c=frag.chars().next().unwrap();out.push(c);i+=c.len_utf8();
    }
    out
}
fn collapse_space(s:&str)->String {s.split_whitespace().collect::<Vec<_>>().join(" ")}
fn pretty_value(key:&str,value:&str)->Result<String,CssError> {
    if key=="background-image" && value.trim()!="none" {
        let mut result=Vec::new();
        for layer in split_top_level(value,',')? {
            let parsed=CssLayer::parse(&layer)?;
            let name=match parsed.kind {LayerKind::Radial=>"radial-gradient",LayerKind::Linear=>"linear-gradient",LayerKind::RepeatingRadial=>"repeating-radial-gradient",LayerKind::RepeatingLinear=>"repeating-linear-gradient"};
            let mut rows=vec![format!("        {name}(")];
            for (n,arg) in parsed.arguments.iter().enumerate() {
                rows.push(format!("            {}{}",readable_colors(&collapse_space(arg)),if n+1<parsed.arguments.len(){","}else{""}));
            }
            rows.push("        )".into());result.push(rows.join("\n"));
        }
        return Ok(result.join(",\n"));
    }
    if key=="box-shadow" && value.trim()!="none" {
        return Ok(split_top_level(value,',')?.iter().map(|x|format!("        {}",readable_colors(&collapse_space(x)))).collect::<Vec<_>>().join(",\n"));
    }
    if key=="background-color" {
        if let Some(value)=solid_hex(value){return Ok(value)}
    }
    Ok(readable_colors(&collapse_space(value)))
}
fn solid_hex(s:&str)->Option<String> {
    let low=s.trim().to_ascii_lowercase();
    if let Some((name,args))=parse_color_function(&low){
        if name!="rgba"{return None}
        let parts=args.split(',').map(str::trim).collect::<Vec<_>>();
        if parts.len()!=4 || parts[3].parse::<f64>().ok()?!=1.0{return None}
        let mut out="#".to_string();
        for channel in &parts[..3] {
            let n=channel.parse::<u8>().ok()?;
            out.push_str(&format!("{n:02x}"));
        }
        return Some(out);
    }
    None
}

#[cfg(test)]
mod tests {
    #[test]
    fn stop_position_edit_modifies_exported_arguments(){
        let mut layer=CssLayer::parse("radial-gradient(ellipse 30% 30% at 50% 50%, rgba(255,0,0,1) 0%, rgba(0,0,0,0) 100%)").unwrap();
        layer.edit_stop_position(0,"21.500000%").unwrap();
        assert!(layer.to_css().contains("rgba(255,0,0,1) 21.500000%"));
        assert_eq!(layer.stops[0].position,"21.500000%");
        assert!(layer.edit_stop_position(9,"10%").is_err());
        assert!(layer.edit_stop_position(0,"10%; background: red").is_err());
    }

    use super::*;
    const CSS:&str = "CSS-NODE { background-color: rgba(255, 20, 0, 1); background-image: radial-gradient(ellipse 30% 35% at 50% 10%, rgba(255, 255, 255, 0.8) 5%, rgba(0, 0, 0, 0) 100%), linear-gradient(180deg, rgb(123, 20, 15) 10%, rgb(0, 0, 0) 30%); background-size: 100% 100%, 85% 100%; background-position: 50% 50%, 50% 50%; background-repeat: no-repeat, no-repeat; border-radius: 60% / 60%; border: 0; border-width: 1.5px; border-style: solid; border-color: transparent; }";
    #[test] fn split_nested(){assert_eq!(split_top_level("a(1,2), b(3, 4)",',').unwrap(),["a(1,2)","b(3, 4)"]);}
    #[test] fn parsing_and_roundtrip(){let s=CssStyle::parse_compact(CSS).unwrap();assert_eq!(s.layer_count().unwrap(),2);assert_eq!(s.family().unwrap(),"strips_relative_l2");let r=s.export("CSS-NODE",Some((19,18))).unwrap();let t=CssStyle::parse_compact(&r).unwrap();assert_eq!(s.layer_count().unwrap(),t.layer_count().unwrap()); assert_eq!(s.family().unwrap(),t.family().unwrap());}
    #[test] fn rejects_url(){assert!(CssStyle::parse("background-image: url(file:///tmp/a);").is_err());}
    #[test] fn rejects_unbalanced(){assert!(CssStyle::parse("background-image: linear-gradient(180deg, red, blue;").is_err());}
    #[test] fn rejects_mismatched_position(){assert!(CssStyle::parse("background-image: linear-gradient(90deg, red, blue); background-size: 100% 100%;").is_err());}
    #[test] fn rejects_budget(){let mut c=String::from("background-image: ");c.push_str(&vec!["linear-gradient(180deg, red, blue)";11].join(", "));c.push(';');assert!(matches!(CssStyle::parse_compact(&c),Err(CssError::Budget{count:11,max:10})));}
    #[test] fn remove_and_insert_sync(){let mut s=CssStyle::parse_compact(CSS).unwrap();let old=s.layers().unwrap()[0].clone();s.remove_layer(0,10).unwrap();assert_eq!(s.layer_count().unwrap(),1);assert_eq!(split_top_level(s.get("background-size").unwrap(),',').unwrap().len(),1);s.insert_layer(0,&old,10).unwrap();assert_eq!(s.layer_count().unwrap(),2);assert_eq!(split_top_level(s.get("background-repeat").unwrap(),',').unwrap().len(),2);}
    #[test] fn coincident_linear_stops_preserve_order(){
        let text="background-image: linear-gradient(180deg, rgba(220, 220, 220, 1) 0%, rgba(210, 210, 210, 1) 42%, rgba(160, 160, 160, 1) 42%, rgba(150, 150, 150, 1) 100%);";
        let style=CssStyle::parse(text).unwrap();
        let layers=style.layers().unwrap();
        assert_eq!(layers[0].stops.len(),4);
        assert_eq!(layers[0].stops[1].position,"42%");
        assert_eq!(layers[0].stops[2].position,"42%");
        assert_ne!(layers[0].stops[1].color,layers[0].stops[2].color);
        let canonical=layers[0].to_css();
        let again=CssLayer::parse(&canonical).unwrap();
        assert_eq!(again.stops[1].color,layers[0].stops[1].color);
        assert_eq!(again.stops[2].color,layers[0].stops[2].color);
    }
    #[test] fn reversed_stops_retained(){let s=CssStyle::parse("background-image: radial-gradient(ellipse 30% 20% at 50% 50%, rgba(1, 2, 3, 0.4) 110%, rgba(3, 4, 5, 0) 15%);").unwrap();let args=&s.layers().unwrap()[0].arguments;assert!(args[1].ends_with("110%"));assert!(args[2].ends_with("15%"));}
    #[test] fn immutable_on_failed_insert(){let mut s=CssStyle::parse_compact(CSS).unwrap();let old=s.key();let layer=s.layers().unwrap()[0].clone();assert!(s.insert_layer(0,&layer,2).is_err());assert_eq!(s.key(),old);}
    #[test] fn typed_geometry_and_color_stops(){
        let mut layer=CssLayer::parse("radial-gradient(ellipse 22% 7% at 50% 9%, rgba(240, 220, 230, 0.9) 3%, rgba(20, 0, 0, 0) 110%)").unwrap();
        assert_eq!(layer.geometry(),Some(GradientGeometry::RadialEllipse{rx_percent:22.0,ry_percent:7.0,cx_percent:50.0,cy_percent:9.0}));
        assert_eq!(RgbaColor::parse(&layer.stops[0].color).unwrap().a,0.9);
        layer.edit_rgba_stop(1,RgbaColor{r:10,g:20,b:30,a:0.25}).unwrap();
        assert!(layer.to_css().contains("rgba(10, 20, 30, 0.25) 110%"));
        layer.set_geometry(GradientGeometry::RadialEllipse{rx_percent:24.0,ry_percent:7.0,cx_percent:50.0,cy_percent:9.0}).unwrap();
        assert!(layer.to_css().contains("ellipse 24% 7% at 50% 9%"));
    }
    #[test] fn comments_allowed(){let s=CssStyle::parse("CSS-NODE { /* safe */ border-radius: 50%; }").unwrap();assert_eq!(s.get("border-radius"),Some("50%"));}
}

#[cfg(test)]
mod f71_border_tests {
    use super::*;
    #[test] fn shorthand_and_order(){
        for (raw,expected) in [("red",[255,255,255,255]),("red blue",[255,0,255,0]),("red blue lime",[255,0,0,0]),("red blue lime white",[255,0,0,255])]{
            let s=CssStyle::parse(&format!("border: 2px solid red; border-color: {raw};")).unwrap();
            assert_eq!(s.border_colors().unwrap().unwrap().map(|c|c.r),expected);
            let x=s.export("CSS-NODE",None).unwrap();assert_eq!(CssStyle::parse(&x).unwrap().export("CSS-NODE",None).unwrap(),x);
        }
        let s=CssStyle::parse("border: 2px solid red; border-right-color: rgba(12, 34, 56, 0.5); border-bottom-color: blue;").unwrap();
        let c=s.border_colors().unwrap().unwrap();assert_eq!(c[1].a,0.5);assert_eq!(c[2].b,255);assert_eq!(c[3].r,255);
        let all=CssStyle::parse("border-top-color:red; border-right-color:blue; border-bottom-color:lime; border-left-color:white;").unwrap();assert_eq!(all.border_colors().unwrap().unwrap().map(|c|c.r),[255,0,0,255]);
        let reset=CssStyle::parse("border: 2px solid red; border-right-color: blue; border: 1px solid lime;").unwrap();assert!(reset.border_colors().unwrap().unwrap().iter().all(|c|c.g==255));
    }
    #[test] fn edit_and_invalid(){
        let mut s=CssStyle::parse("border: 1px solid red; border-color: red rgba(1, 2, 3, 0.25) blue transparent;").unwrap();
        let old=s.border_colors().unwrap().unwrap();let next=RgbaColor{r:4,g:5,b:6,a:0.75};s.set_border_side(1,next,10).unwrap();let v=s.border_colors().unwrap().unwrap();assert_eq!(v,[old[0],next,old[2],old[3]]);
        let before=s.clone();assert!(s.set_border_side(4,next,10).is_err());assert_eq!(s,before);
        let w=CssStyle::parse("border-width: 1px 0px 3px;").unwrap();assert_eq!(w.border_widths(),Some([1.0,0.0,3.0,0.0]));
        let h=CssStyle::parse("border-color: #1238 #1238 #1238 #1238;").unwrap();assert_eq!(h.key(),CssStyle::parse("border-color: #1238;").unwrap().key());
        for x in ["red blue lime white black","red, blue","rgba(1,2,3,2) blue","red bogus","red rgba(1,2,3,0.5","red rgb(256,0,0)"]{assert!(CssStyle::parse(&format!("border-color: {x};")).is_err(),"{x}");}
        assert!(CssStyle::parse("border: 1px solid red blue;").is_err());
        assert!(CssStyle::parse("border-top-color: red;").is_err());
        s.set("border-color","red bogus");assert!(s.validate(10).is_err());
    }
}

#[cfg(test)]
mod beta52_fixed_tests {
    use super::*;
    #[test] fn fixed_properties_survive_edit_and_export() {
        let mut s=CssStyle::parse("button { background-color: #aaaaaa; color: #000000; padding: 1px 0 1px 0; margin: 3px; font-family: \"Sans\"; min-width: 17px; }").unwrap();
        s.set("background-color","rgba(20, 30, 40, 1)");
        let out=s.export("CSS-NODE",Some((11,21))).unwrap();
        for prop in ["color: #000000;","padding: 1px 0 1px 0;","margin: 3px;","font-family: \"Sans\";","min-width: 17px;"] {assert!(out.contains(prop),"{prop}");}
        assert_eq!(CssStyle::parse(&out).unwrap().export("CSS-NODE",Some((11,21))).unwrap(),out);
    }
    #[test] fn shorthand_order_is_part_of_identity() {
        let a=CssStyle::parse("padding-left: 4px; padding: 1px; background-color: red;").unwrap();
        let b=CssStyle::parse("padding: 1px; padding-left: 4px; background-color: red;").unwrap();
        assert_ne!(a.key(),b.key());
        let s=a.export("CSS-NODE",None).unwrap();assert!(s.find("padding-left:").unwrap()<s.find("padding:").unwrap());
        let s=b.export("CSS-NODE",None).unwrap();assert!(s.find("padding:").unwrap()<s.find("padding-left:").unwrap());
        let c=CssStyle::parse("padding-left: 4px; background-color: red;").unwrap();
        let s=c.export("CSS-NODE",None).unwrap();assert!(s.find("padding:").unwrap()<s.find("padding-left:").unwrap());
    }
    #[test] fn rejects_dynamic_and_resource_declarations() {
        for css in ["color: url(file:///tmp/a);", "animation-name: test;", "border-image-source: linear-gradient(red, blue);", "-gtk-icon-theme: Foo;", "font-family: x\\41;", "@import 'x'; button {color: red;}"] {assert!(CssStyle::parse(css).is_err(),"{css}");}
    }
    #[test] fn old_neutral_export_is_unchanged() {
        let s=CssStyle::parse("CSS-NODE { background-color: red; padding: 0; margin: 0; outline: none; border-image: none; min-width: 11px; min-height: 21px; }").unwrap();
        assert!(!s.export("CSS-NODE",Some((11,21))).unwrap().contains(FIXED_MARKER));
    }
}


#[cfg(test)]
mod beta631_dynamic_tests {
    use super::*;
    const G: &str = "linear-gradient(180deg, rgba(20, 30, 40, 1) 0%, rgba(80, 90, 100, 1) 100%)";
    fn fixture() -> CssStyle {
        CssStyle::parse_compact(&format!("background-image: {G}, {G}; background-size: calc(100% - 4px) 2px, calc(100% - 4px) calc(100% - 4px); background-position: 2px 0%, 2px 2px; background-repeat: no-repeat, no-repeat;")).unwrap()
    }
    #[test]
    fn typed_dynamic_geometry_and_roundtrip() {
        let s=fixture();
        assert!(s.has_dynamic_background_size());
        let pairs=s.background_size_pairs().unwrap().unwrap();
        assert_eq!(pairs[0],[BackgroundSizeLength::Dynamic{percent:100.0,pixel_offset:-4.0},BackgroundSizeLength::Pixels(2.0)]);
        assert_eq!(pairs[1][1],BackgroundSizeLength::Dynamic{percent:100.0,pixel_offset:-4.0});
        assert_eq!(BackgroundSizeLength::parse("calc(50.5% + 2.25px)"),Some(BackgroundSizeLength::Dynamic{percent:50.5,pixel_offset:2.25}));
        for size in [None,Some((5,5)),Some((100,25))] {
            let export=s.export("CSS-NODE",size).unwrap();
            let recovered=CssStyle::parse_compact(&export).unwrap();
            assert_eq!(s.get("background-size"),recovered.get("background-size"));
            assert_eq!(export,recovered.export("CSS-NODE",size).unwrap());
        }
    }
    #[test]
    fn bounded_grammar_rejects_invalid_expressions() {
        for token in ["calc(100%-4px)", "calc(100% -4px)", "calc(100% - 4)", "calc(100px - 4%)", "calc(100% - 4em)", "calc(100.% - 4px)", "calc(100% - 4.px)", "calc(100% * 4px)", "calc(100% / 0px)", "calc(100% - 4px + 1px)", "calc(calc(100% - 4px) + 2px)", "calc(NaN% - 4px)", "calc(1e2% - 4px)", "calc(100% - -4px)", "calc(100% - +4px)", "calc(1001% - 4px)", "calc(100% - 4097px)", "calc(100% - 4px)junk", "calc(100% - 4px", "calc(100% - 4px))", "calc(var(--x) - 4px)", "calc(100% - url(x))"] {
            assert!(BackgroundSizeLength::parse(token).is_none(),"{token}");
            let css=format!("background-image: {G}; background-size: {token} 2px; background-position: 0% 0%;");
            assert!(CssStyle::parse_compact(&css).is_err(),"{token}");
        }
    }
    #[test]
    fn bounded_dynamic_pairs_and_layer_alignment() {
        for (size,pos) in [("calc(100% - 4px)","0% 0%"), ("calc(100% - 4px) 2px 3px","0% 0%"), ("calc(100% - 4px) 2px,","0% 0%"), ("calc(100% - 4px) 2px, 2px 2px","0% 0%")] {
            assert!(CssStyle::parse_compact(&format!("background-image: {G}; background-size: {size}; background-position: {pos};")).is_err());
        }
        let mut draft=fixture();draft.set("background-size","calc(100% * 2px) 2px, 2px 2px");
        assert!(draft.validate(10).is_err());assert!(draft.export("CSS-NODE",None).is_err());
    }
    #[test]
    fn layer_operations_keep_dynamic_tokens_in_sync() {
        let mut s=fixture();let layer=s.layers().unwrap()[0].clone();
        let original=s.key();s.replace_layer(0,&layer,10).unwrap();assert_eq!(s.key(),original);
        s.remove_layer(0,10).unwrap();assert_eq!(s.get("background-size"),Some("calc(100% - 4px) calc(100% - 4px)"));assert_eq!(s.get("background-position"),Some("2px 2px"));
        s.insert_layer(0,&layer,10).unwrap();assert_eq!(s.get("background-size"),Some("100% 100%, calc(100% - 4px) calc(100% - 4px)"));assert_eq!(s.get("background-position"),Some("50% 50%, 2px 2px"));assert_eq!(s.get("background-repeat"),Some("no-repeat, no-repeat"));
        let before=s.key();assert!(s.insert_layer(0,&layer,2).is_err());assert_eq!(s.key(),before);
        s.set("background-size","2px 2px");let before=s.key();assert!(s.remove_layer(1,10).is_err());assert_eq!(s.key(),before);
    }
    #[test]
    fn beta72_dynamic_positions_and_stops() {
        let css = format!("background-image: {G}; background-size: 2px 100%; background-position: calc(100% - 4px) 0%; background-repeat: no-repeat;");
        let style=CssStyle::parse_compact(&css).unwrap();
        assert!(style.has_dynamic_background_size());
        let exported=style.export("CSS-NODE",None).unwrap();
        assert!(exported.contains("calc(100% - 4px) 0%"));
        let reparsed=CssStyle::parse_compact(&exported).unwrap();
        assert_eq!(style.get("background-position"),reparsed.get("background-position"));
        for bad in ["calc(100% * 4px) 0%", "calc(100% - 4097px) 0%", "calc(100% - 2px) 0% 1px", "calc(100% - 2px), 0%"] {
            assert!(CssStyle::parse_compact(&format!("background-image: {G}; background-size: 2px 100%; background-position: {bad};")).is_err());
        }
        let dynamic="background-image: linear-gradient(180deg, rgba(0,0,0,1) 0.5px, rgba(255,255,255,1) calc(100% - 0.5px)); background-size: 100% 100%; background-position: 0% 0%;";
        let d=CssStyle::parse_compact(dynamic).unwrap();
        assert!(d.has_dynamic_background_size());
        assert!(d.export("CSS-NODE",None).unwrap().contains("calc(100% - 0.5px)"));
    }
}
