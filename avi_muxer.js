/* Pure-ES5 RIFF AVI (MJPEG video + 8kHz PCM audio) Muxer for KaiOS 2.5 & 3.x Flip Phones.
 *
 * Produces a standards-compliant .avi file directly in memory (< 3 MB RAM) from:
 *   - An array of JPEG Uint8Array keyframes (from HTML5 Canvas toDataURL('image/jpeg'))
 *   - Raw 8 kHz 8-bit unsigned mono PCM audio samples (Uint8Array)
 *
 * Works on KaiOS 2.5 (Gecko 48) with ZERO MediaRecorder, ZERO WASM, and ZERO FFmpeg,
 * and uploads cleanly to YouTube Data API v3 (which natively transcodes MJPEG+PCM AVI).
 */
(function (root) {
  "use strict";

  function u16(arr, off, v) {
    arr[off] = v & 0xff;
    arr[off + 1] = (v >>> 8) & 0xff;
  }

  function u32(arr, off, v) {
    arr[off] = v & 0xff;
    arr[off + 1] = (v >>> 8) & 0xff;
    arr[off + 2] = (v >>> 16) & 0xff;
    arr[off + 3] = (v >>> 24) & 0xff;
  }

  function fourcc(arr, off, s) {
    arr[off] = s.charCodeAt(0);
    arr[off + 1] = s.charCodeAt(1);
    arr[off + 2] = s.charCodeAt(2);
    arr[off + 3] = s.charCodeAt(3);
  }

  function dataUrlToBytes(dataUrl) {
    var comma = dataUrl.indexOf(",");
    var b64 = comma >= 0 ? dataUrl.slice(comma + 1) : dataUrl;
    var bin = atob(b64);
    var out = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) {
      out[i] = bin.charCodeAt(i) & 0xff;
    }
    return out;
  }

  function makeChunk(tag, payload) {
    var pad = payload.length & 1;
    var buf = new Uint8Array(8 + payload.length + pad);
    fourcc(buf, 0, tag);
    u32(buf, 4, payload.length);
    buf.set(payload, 8);
    return buf;
  }

  function makeList(listType, parts) {
    var total = 4;
    for (var i = 0; i < parts.length; i++) total += parts[i].length;
    var buf = new Uint8Array(8 + total);
    fourcc(buf, 0, "LIST");
    u32(buf, 4, total);
    fourcc(buf, 8, listType);
    var off = 12;
    for (var j = 0; j < parts.length; j++) {
      buf.set(parts[j], off);
      off += parts[j].length;
    }
    return buf;
  }

  /*
   * opts: {
   *   width: 240,
   *   height: 426,
   *   fps: 1,                  // 1 fps keeps total AVI tiny (~250 KB for a 20s Short!)
   *   frames: [Uint8Array...], // One JPEG frame per video tick (totalFrames = durationSec * fps)
   *   pcmBytes: Uint8Array,    // 8-bit unsigned mono PCM audio
   *   sampleRate: 8000
   * }
   */
  function muxAviMjpegPcm(opts) {
    var width = opts.width || 240;
    var height = opts.height || 426;
    var fps = opts.fps || 1;
    var frames = opts.frames || [];
    var pcm = opts.pcmBytes || new Uint8Array(0);
    var sampleRate = opts.sampleRate || 8000;
    var totalFrames = frames.length;
    var usPerFrame = Math.round(1000000 / fps);

    var maxFrameSize = 0;
    for (var i = 0; i < totalFrames; i++) {
      if (frames[i].length > maxFrameSize) maxFrameSize = frames[i].length;
    }

    /* 1. avih (56 bytes) */
    var avih = new Uint8Array(56);
    u32(avih, 0, usPerFrame);
    u32(avih, 4, maxFrameSize * fps + sampleRate);
    u32(avih, 12, 0x10);       /* AVIF_HASINDEX */
    u32(avih, 16, totalFrames);
    u32(avih, 24, 2);          /* 2 streams: video + audio */
    u32(avih, 28, maxFrameSize);
    u32(avih, 32, width);
    u32(avih, 36, height);

    /* 2. Video stream header (strh: 56 bytes, strf BITMAPINFOHEADER: 40 bytes) */
    var vStrh = new Uint8Array(56);
    fourcc(vStrh, 0, "vids");
    fourcc(vStrh, 4, "MJPG");
    u32(vStrh, 20, 1);           /* dwScale */
    u32(vStrh, 24, fps);         /* dwRate */
    u32(vStrh, 32, totalFrames); /* dwLength */
    u32(vStrh, 36, maxFrameSize);
    u32(vStrh, 40, 0xffffffff);
    u16(vStrh, 52, width);
    u16(vStrh, 54, height);

    var vStrf = new Uint8Array(40);
    u32(vStrf, 0, 40);
    u32(vStrf, 4, width);
    u32(vStrf, 8, height);
    u16(vStrf, 12, 1);           /* planes */
    u16(vStrf, 14, 24);          /* bitCount */
    fourcc(vStrf, 16, "MJPG");
    u32(vStrf, 20, width * height * 3);

    var strlVid = makeList("strl", [makeChunk("strh", vStrh), makeChunk("strf", vStrf)]);

    /* 3. Audio stream header (strh: 56 bytes, strf WAVEFORMATEX: 18 bytes) */
    var aStrh = new Uint8Array(56);
    fourcc(aStrh, 0, "auds");
    u32(aStrh, 20, 1);           /* dwScale */
    u32(aStrh, 24, sampleRate);  /* dwRate */
    u32(aStrh, 32, pcm.length);  /* dwLength (samples) */
    u32(aStrh, 36, sampleRate);
    u32(aStrh, 40, 0xffffffff);
    u32(aStrh, 44, 1);           /* dwSampleSize = 1 byte (8-bit mono) */

    var aStrf = new Uint8Array(18);
    u16(aStrf, 0, 1);            /* WAVE_FORMAT_PCM */
    u16(aStrf, 2, 1);            /* mono */
    u32(aStrf, 4, sampleRate);
    u32(aStrf, 8, sampleRate);   /* byteRate */
    u16(aStrf, 12, 1);           /* blockAlign */
    u16(aStrf, 14, 8);           /* bitsPerSample */
    u16(aStrf, 16, 0);

    var strlAud = makeList("strl", [makeChunk("strh", aStrh), makeChunk("strf", aStrf)]);
    var hdrl = makeList("hdrl", [makeChunk("avih", avih), strlVid, strlAud]);

    /* 4. Interleaved movi chunks + idx1 index entries */
    var moviParts = [];
    var idxEntries = [];
    var moviOffset = 4; /* offsets inside idx1 are relative to 'movi' fourcc */
    var bytesPerTick = Math.floor(sampleRate / fps);
    var pcmPos = 0;

    for (var f = 0; f < totalFrames; f++) {
      var vChunk = makeChunk("00dc", frames[f]);
      moviParts.push(vChunk);
      idxEntries.push({ tag: "00dc", flags: 0x10, offset: moviOffset, size: frames[f].length });
      moviOffset += vChunk.length;

      if (pcmPos < pcm.length) {
        var endPos = (f === totalFrames - 1) ? pcm.length : Math.min(pcm.length, pcmPos + bytesPerTick);
        if (endPos > pcmPos) {
          var slice = pcm.subarray(pcmPos, endPos);
          var aChunk = makeChunk("01wb", slice);
          moviParts.push(aChunk);
          idxEntries.push({ tag: "01wb", flags: 0x10, offset: moviOffset, size: slice.length });
          moviOffset += aChunk.length;
          pcmPos = endPos;
        }
      }
    }

    var movi = makeList("movi", moviParts);

    /* 5. idx1 chunk (16 bytes per entry) */
    var idxBody = new Uint8Array(idxEntries.length * 16);
    for (var k = 0; k < idxEntries.length; k++) {
      var e = idxEntries[k];
      fourcc(idxBody, k * 16, e.tag);
      u32(idxBody, k * 16 + 4, e.flags);
      u32(idxBody, k * 16 + 8, e.offset);
      u32(idxBody, k * 16 + 12, e.size);
    }
    var idx1 = makeChunk("idx1", idxBody);

    /* 6. Final RIFF AVI container */
    var riffSize = 4 + hdrl.length + movi.length + idx1.length;
    var out = new Uint8Array(8 + riffSize);
    fourcc(out, 0, "RIFF");
    u32(out, 4, riffSize);
    fourcc(out, 8, "AVI ");
    var pos = 12;
    out.set(hdrl, pos); pos += hdrl.length;
    out.set(movi, pos); pos += movi.length;
    out.set(idx1, pos);
    return out;
  }

  root.MavisAviMuxer = {
    dataUrlToBytes: dataUrlToBytes,
    muxAviMjpegPcm: muxAviMjpegPcm
  };
})(typeof window !== "undefined" ? window : global);
