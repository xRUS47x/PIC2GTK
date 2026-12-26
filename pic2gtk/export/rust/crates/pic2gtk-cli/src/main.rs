//! CSS-only native boundary: one-shot CLI and bounded persistent export protocol.
use pic2gtk_ir::{CssStyle, ParseOptions, LEGACY_MAX_LAYERS};
use std::{env, fs, io::{self, Read, Write}, process};

type Error = Box<dyn std::error::Error>;
const MAGIC: &[u8] = b"P2GX1";
const MAX_INPUT: usize = 150_000;
const MAX_OUTPUT: usize = 262_144;

fn read_css(path: &str) -> Result<String, Error> {
    if path == "-" {
        let mut text = String::new();
        io::stdin().read_to_string(&mut text)?;
        Ok(text)
    } else {
        Ok(fs::read_to_string(path)?)
    }
}

fn canonical(css: &str, max: usize, dims: Option<(usize, usize)>) -> Result<String, Error> {
    let parsed = CssStyle::parse_with(css, ParseOptions { max_layers: max })?;
    Ok(parsed.export(if dims.is_some() { "CSS-NODE" } else { "button.pic2gtk" }, dims)?)
}

fn reply(out: &mut impl Write, status: u8, data: &[u8]) -> io::Result<()> {
    if data.len() > MAX_OUTPUT {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "export reply too large"));
    }
    out.write_all(&[status])?;
    out.write_all(&(data.len() as u32).to_le_bytes())?;
    out.write_all(data)?;
    out.flush()
}

// One request at a time: u32 length + UTF-8 CSS. Reply u8 status + u32 length + payload.
// A CSS rejection is recoverable; malformed framing terminates the stream.
fn serve(input: &mut impl Read, out: &mut impl Write) -> Result<(), Error> {
    out.write_all(MAGIC)?;
    out.flush()?;
    loop {
        let mut head = [0u8; 4];
        match input.read_exact(&mut head[..1]) {
            Ok(()) => {},
            Err(e) if e.kind() == io::ErrorKind::UnexpectedEof => return Ok(()),
            Err(e) => return Err(e.into()),
        }
        input.read_exact(&mut head[1..])?;
        let len = u32::from_le_bytes(head) as usize;
        if len == 0 || len > MAX_INPUT { return Err("invalid export frame length".into()); }
        let mut data = vec![0; len];
        input.read_exact(&mut data)?;
        let result = std::str::from_utf8(&data).map_err(|e| -> Error { Box::new(e) })
            .and_then(|css| canonical(css, 10, None));
        match result {
            Ok(css) => reply(out, 0, css.as_bytes())?,
            Err(e) => {
                // Match the one-shot CLI stderr contract, including newline.
                let error = format!("PIC2GTK R9-F4: {e}\n");
                reply(out, 1, error.as_bytes())?;
            }
        }
    }
}

fn run() -> Result<(), Error> {
    let args: Vec<String> = env::args().skip(1).collect();
    if args.len() == 1 && args[0] == "serve-export" {
        return serve(&mut io::stdin().lock(), &mut io::stdout().lock());
    }
    let usage = "Usage: pic2gtk-cli {validate|inspect|export} <file.css|-> [max_layers] [width height] | serve-export";
    if args.len() < 2 { return Err(usage.into()); }
    let max = args.get(2).map(|v| v.parse::<usize>()).transpose()?.unwrap_or(LEGACY_MAX_LAYERS);
    let css = read_css(&args[1])?;
    if args[0] == "export" {
        let dims = if args.len() >= 5 { Some((args[3].parse::<usize>()?, args[4].parse::<usize>()?)) } else { None };
        print!("{}", canonical(&css, max, dims)?);
        return Ok(());
    }
    let parsed = CssStyle::parse_with(&css, ParseOptions { max_layers: max })?;
    match args[0].as_str() {
        "validate" => println!("VALID layers={} family={} scale_hint={}", parsed.layer_count()?, parsed.family()?, parsed.scale_reliability_hint()),
        "inspect" => {
            println!("family={} layers={}", parsed.family()?, parsed.layer_count()?);
            for (n, layer) in parsed.layers()?.iter().enumerate() {
                println!("layer[{}] {:?} stops={}", n, layer.kind, layer.stops.len());
            }
        }
        _ => return Err(usage.into()),
    }
    Ok(())
}

fn main() {
    if let Err(error) = run() {
        eprintln!("PIC2GTK R9-F4: {error}");
        process::exit(2);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn frame(buf: &mut Vec<u8>, css: &[u8]) {
        buf.extend_from_slice(&(css.len() as u32).to_le_bytes());
        buf.extend_from_slice(css);
    }
    #[test]
    fn service_rejection_does_not_desynchronize() {
        let css = b"button.pic2gtk { background-color: rgba(214, 204, 204, 1); }";
        let mut input = Vec::new();
        frame(&mut input, css);
        frame(&mut input, b"button.pic2gtk { background-image: url(test.png); }");
        frame(&mut input, css);
        let mut out = Vec::new();
        serve(&mut &input[..], &mut out).unwrap();
        assert_eq!(&out[..5], MAGIC);
        let mut cursor = &out[5..];
        for status in [0u8, 1, 0] {
            let mut h = [0u8; 5];
            cursor.read_exact(&mut h).unwrap();
            assert_eq!(h[0], status);
            let mut payload = vec![0; u32::from_le_bytes(h[1..].try_into().unwrap()) as usize];
            cursor.read_exact(&mut payload).unwrap();
            if status == 0 { assert_eq!(payload, canonical(std::str::from_utf8(css).unwrap(), 10, None).unwrap().into_bytes()); }
        }
        assert!(cursor.is_empty());
    }
    #[test]
    fn malformed_frames_fail_closed() {
        for input in [vec![1,0], vec![0,0,0,0], vec![255,255,255,255], vec![3,0,0,0,65]] {
            assert!(serve(&mut &input[..], &mut Vec::new()).is_err());
        }
    }
}
