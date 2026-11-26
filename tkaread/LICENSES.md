# tkaread: licences

## The package as a whole

tkaread loads a native Oodle decoder that is treated as GPL-3.0-or-later (see below). With its `native/` folder,
tkaread is therefore distributed under the terms of the GNU General Public License, version 3 or later
(`native/LICENSE-GPL-3.0.txt`). The individual files keep the licences named below; the Python files can be used
under MIT on their own.

## tkaread's Python files

MIT:

    MIT License

    Copyright (c) 2026 tkaread contributors

    Permission is hereby granted, free of charge, to any person obtaining a copy
    of this software and associated documentation files (the "Software"), to deal
    in the Software without restriction, including without limitation the rights
    to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
    copies of the Software, and to permit persons to whom the Software is
    furnished to do so, subject to the following conditions:

    The above copyright notice and this permission notice shall be included in all
    copies or substantial portions of the Software.

    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
    IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
    FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
    AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
    LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
    OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
    SOFTWARE.

## Pak and asset library (`converters/`)

The files listed in `converters/SOURCE.txt` are AltUI's pak and asset library (AltUI 2.12.0), copied unchanged,
MIT, Copyright (c) 2026 Zyiakk. The licence text is the one above.

## Native Oodle decoder (`native/tkaoodle.dll`, `native/libtkaoodle.so`)

A C entry point (source in `native/src/`) around [oozextract](https://github.com/lvlvllvlvllvlvl/oozextract) 0.5.7. oozextract declares the MIT
licence; its repository describes it as a Rust port of [ooz](https://github.com/powzix/ooz), which is licensed under
the GPL, version 3. As a precaution the two libraries are treated as derived from ooz and distributed under
GPL-3.0-or-later. `native/NOTICES.txt` has the notices of the crates built into them, and `native/src/vendor/` the
unchanged source of oozextract 0.5.7.
