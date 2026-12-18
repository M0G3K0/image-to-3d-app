import { Injectable } from '@angular/core';

export const MAX_IMAGE_FILE_BYTES = 20 * 1024 * 1024;
export const MAX_IMAGE_PIXELS = 16_000_000;
export const MAX_ORIENTED_PNG_BYTES = 80 * 1024 * 1024;

export type SupportedImageFormat = 'png' | 'jpeg' | 'webp';

export interface PreparedDraftImage {
  originalFile: File;
  orientedPng: Blob;
  width: number;
  height: number;
  animated: boolean;
}

export class ImageImportError extends Error {
  constructor(
    readonly reason: 'unsupported_format' | 'too_large' | 'invalid_image' | 'decoder_unavailable',
  ) {
    super(reason);
  }
}

/** ブラウザー標準のデコーダーで入力形式を判定し、向き補正済みPNGを作る。 */
@Injectable({ providedIn: 'root' })
export class ImageImportService {
  async prepare(file: File): Promise<PreparedDraftImage> {
    if (file.size <= 0 || file.size > MAX_IMAGE_FILE_BYTES) throw new ImageImportError('too_large');
    const bytes = new Uint8Array(await file.arrayBuffer());
    const format = detectSupportedFormat(bytes);
    if (!format) throw new ImageImportError('unsupported_format');
    const sourceDimensions = readDimensions(bytes, format);
    if (
      !sourceDimensions ||
      sourceDimensions.width <= 0 ||
      sourceDimensions.height <= 0 ||
      sourceDimensions.width * sourceDimensions.height > MAX_IMAGE_PIXELS
    ) {
      throw new ImageImportError('too_large');
    }
    if (typeof createImageBitmap !== 'function') throw new ImageImportError('decoder_unavailable');

    let bitmap: ImageBitmap;
    try {
      bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' });
    } catch {
      throw new ImageImportError('invalid_image');
    }
    try {
      if (
        bitmap.width <= 0 ||
        bitmap.height <= 0 ||
        bitmap.width * bitmap.height > MAX_IMAGE_PIXELS
      ) {
        throw new ImageImportError('too_large');
      }
      const canvas = document.createElement('canvas');
      canvas.width = bitmap.width;
      canvas.height = bitmap.height;
      const context = canvas.getContext('2d');
      if (!context) throw new ImageImportError('decoder_unavailable');
      context.drawImage(bitmap, 0, 0);
      const orientedPng = await new Promise<Blob>((resolve, reject) => {
        canvas.toBlob(
          (blob) => (blob ? resolve(blob) : reject(new ImageImportError('invalid_image'))),
          'image/png',
        );
      });
      if (orientedPng.size > MAX_ORIENTED_PNG_BYTES) throw new ImageImportError('too_large');
      return {
        originalFile: file,
        orientedPng,
        width: bitmap.width,
        height: bitmap.height,
        animated: isAnimated(bytes, format),
      };
    } finally {
      bitmap.close();
    }
  }
}

export function detectSupportedFormat(bytes: Uint8Array): SupportedImageFormat | undefined {
  if (bytes.length >= 8 && bytes.subarray(0, 8).join(',') === '137,80,78,71,13,10,26,10')
    return 'png';
  if (bytes.length >= 3 && bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff)
    return 'jpeg';
  if (bytes.length >= 12 && text(bytes, 0, 4) === 'RIFF' && text(bytes, 8, 12) === 'WEBP')
    return 'webp';
  return undefined;
}

function readDimensions(
  bytes: Uint8Array,
  format: SupportedImageFormat,
): { width: number; height: number } | undefined {
  if (format === 'png' && bytes.length >= 24 && text(bytes, 12, 16) === 'IHDR') {
    return { width: readU32Be(bytes, 16), height: readU32Be(bytes, 20) };
  }
  if (format === 'jpeg') return jpegDimensions(bytes);
  if (format === 'webp') return webpDimensions(bytes);
  return undefined;
}

function jpegDimensions(bytes: Uint8Array): { width: number; height: number } | undefined {
  let offset = 2;
  while (offset + 9 < bytes.length) {
    if (bytes[offset] !== 0xff) return undefined;
    while (bytes[offset] === 0xff) offset++;
    const marker = bytes[offset++];
    if (marker === 0xd9 || marker === 0xda) return undefined;
    if (marker === 0x01 || (marker >= 0xd0 && marker <= 0xd7)) continue;
    const length = readU16Be(bytes, offset);
    if (length < 2 || offset + length > bytes.length) return undefined;
    if (
      [0xc0, 0xc1, 0xc2, 0xc3, 0xc5, 0xc6, 0xc7, 0xc9, 0xca, 0xcb, 0xcd, 0xce, 0xcf].includes(
        marker,
      )
    ) {
      return { height: readU16Be(bytes, offset + 3), width: readU16Be(bytes, offset + 5) };
    }
    offset += length;
  }
  return undefined;
}

function webpDimensions(bytes: Uint8Array): { width: number; height: number } | undefined {
  let offset = 12;
  while (offset + 8 <= bytes.length) {
    const kind = text(bytes, offset, offset + 4);
    const length = readU32Le(bytes, offset + 4);
    const data = offset + 8;
    if (length < 0 || data + length > bytes.length) return undefined;
    if (kind === 'VP8X' && length >= 10) {
      return {
        width: 1 + readU24Le(bytes, data + 4),
        height: 1 + readU24Le(bytes, data + 7),
      };
    }
    if (
      kind === 'VP8 ' &&
      length >= 10 &&
      bytes[data + 3] === 0x9d &&
      bytes[data + 4] === 0x01 &&
      bytes[data + 5] === 0x2a
    ) {
      return {
        width: readU16Le(bytes, data + 6) & 0x3fff,
        height: readU16Le(bytes, data + 8) & 0x3fff,
      };
    }
    if (kind === 'VP8L' && length >= 5 && bytes[data] === 0x2f) {
      return {
        width: 1 + bytes[data + 1] + ((bytes[data + 2] & 0x3f) << 8),
        height:
          1 + (bytes[data + 2] >> 6) + (bytes[data + 3] << 2) + ((bytes[data + 4] & 0x0f) << 10),
      };
    }
    offset = data + length + (length & 1);
  }
  return undefined;
}

function isAnimated(bytes: Uint8Array, format: SupportedImageFormat): boolean {
  if (format === 'png') {
    let offset = 8;
    while (offset + 12 <= bytes.length) {
      const length = readU32Be(bytes, offset);
      if (offset + 12 + length > bytes.length) return false;
      const kind = text(bytes, offset + 4, offset + 8);
      if (kind === 'acTL') return true;
      if (kind === 'IEND') return false;
      offset += 12 + length;
    }
  }
  if (format === 'webp') {
    let offset = 12;
    while (offset + 8 <= bytes.length) {
      const kind = text(bytes, offset, offset + 4);
      const length = readU32Le(bytes, offset + 4);
      if (kind === 'ANIM' || kind === 'ANMF') return true;
      offset += 8 + length + (length & 1);
      if (length < 0 || offset > bytes.length) return false;
    }
  }
  return false;
}

function text(bytes: Uint8Array, start: number, end: number): string {
  return String.fromCharCode(...bytes.subarray(start, end));
}

function readU16Be(bytes: Uint8Array, offset: number): number {
  return (bytes[offset] << 8) | bytes[offset + 1];
}

function readU32Be(bytes: Uint8Array, offset: number): number {
  return (
    bytes[offset] * 0x1000000 +
    (bytes[offset + 1] << 16) +
    (bytes[offset + 2] << 8) +
    bytes[offset + 3]
  );
}

function readU16Le(bytes: Uint8Array, offset: number): number {
  return bytes[offset] | (bytes[offset + 1] << 8);
}

function readU24Le(bytes: Uint8Array, offset: number): number {
  return bytes[offset] | (bytes[offset + 1] << 8) | (bytes[offset + 2] << 16);
}

function readU32Le(bytes: Uint8Array, offset: number): number {
  return (
    (bytes[offset] |
      (bytes[offset + 1] << 8) |
      (bytes[offset + 2] << 16) |
      (bytes[offset + 3] << 24)) >>>
    0
  );
}
