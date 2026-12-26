# Third-party dependencies

PIC2GTK's MIT License applies to the project's own source code and
documentation. It does not replace third-party license terms. The source
archive does not bundle the installed system or Python libraries, Rust
registry crates, or external image datasets.

| Dependency | Upstream project and licensing information |
| --- | --- |
| GTK 3 | [GTK documentation](https://docs.gtk.org/gtk3/) (LGPL-2.1-or-later) |
| GLib and GObject | [GLib source and licensing](https://gitlab.gnome.org/GNOME/glib) |
| Cairo | [Cairo project](https://cairographics.org/) (LGPL 2.1 or MPL 1.1) |
| NumPy | [NumPy project](https://numpy.org/about/) (BSD) |
| SciPy | [SciPy project](https://scipy.org/about/) (BSD) |
| Pillow | [Pillow license](https://github.com/python-pillow/Pillow/blob/main/LICENSE) (MIT-CMU) |

PIC2GTK uses system GTK, GLib/GObject and Cairo shared libraries and installed
Python packages. The two Rust packages use the Rust standard library and an
internal path dependency; the source archive does not vendor external crates.
The C compiler, Cargo, optional Node.js, and Xvfb are external tools, not
bundled application code.

The analytical radial-gradient implementation in
`pic2gtk/rendering/forward.py` documents its reference to GTK 3.24.41's
`gtkcssimageradial.c` draw behavior. The reference describes the derivation
used in PIC2GTK, rather than a bundled copy of GTK's C implementation.

If distributing binaries, containers, or bundled dependencies later, review
the licenses and notices of the exact versions and their transitive
dependencies. Input images and other user-provided materials may be subject
to their own rights and restrictions; the MIT License for PIC2GTK does not
license those materials.
