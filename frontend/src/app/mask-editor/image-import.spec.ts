import {
  ImageImportError,
  ImageImportService,
  MAX_IMAGE_FILE_BYTES,
  MAX_IMAGE_PIXELS,
  detectSupportedFormat,
} from './image-import';

describe('ImageImportService', () => {
  const originalCreateElement = document.createElement.bind(document);
  let bitmap: { width: number; height: number; close: ReturnType<typeof vi.fn> };
  let canvas: HTMLCanvasElement;
  let drawImage: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    bitmap = { width: 3, height: 2, close: vi.fn() };
    drawImage = vi.fn();
    canvas = {
      width: 0,
      height: 0,
      getContext: vi.fn(() => ({ drawImage })) as unknown as HTMLCanvasElement['getContext'],
      toBlob: vi.fn((callback: BlobCallback, type?: string) =>
        callback(new Blob(['oriented'], { type })),
      ),
    } as unknown as HTMLCanvasElement;
    vi.spyOn(document, 'createElement').mockImplementation((tagName: string) =>
      tagName === 'canvas' ? canvas : originalCreateElement(tagName),
    );
    vi.stubGlobal('createImageBitmap', vi.fn().mockResolvedValue(bitmap));
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('PNG・JPEG・WebPの署名を識別し、ブラウザーの向き補正を使って元データを保つ', async () => {
    const service = new ImageImportService();
    const file = new File([arrayBuffer(pngHeader(3, 2))], 'photo.png', { type: 'image/png' });

    expect(detectSupportedFormat(new Uint8Array(await file.arrayBuffer()))).toBe('png');
    const prepared = await service.prepare(file);

    expect(prepared.originalFile).toBe(file);
    expect(prepared.width).toBe(3);
    expect(prepared.height).toBe(2);
    expect(prepared.orientedPng.type).toBe('image/png');
    expect(prepared.animated).toBe(false);
    expect(createImageBitmap).toHaveBeenCalledWith(file, { imageOrientation: 'from-image' });
    expect(drawImage).toHaveBeenCalledWith(bitmap, 0, 0);
    expect(bitmap.close).toHaveBeenCalledOnce();
  });

  it('JPEGとWebPの寸法を確認して向き補正済みPNGに取り込む', async () => {
    const service = new ImageImportService();
    const jpeg = new File([arrayBuffer(jpegHeader(3, 2))], 'photo.jpg', { type: 'image/jpeg' });
    const webp = new File([arrayBuffer(webpHeader(3, 2))], 'photo.webp', { type: 'image/webp' });

    expect(detectSupportedFormat(new Uint8Array(await jpeg.arrayBuffer()))).toBe('jpeg');
    expect(detectSupportedFormat(new Uint8Array(await webp.arrayBuffer()))).toBe('webp');
    await expect(service.prepare(jpeg)).resolves.toMatchObject({ width: 3, height: 2 });
    await expect(service.prepare(webp)).resolves.toMatchObject({ width: 3, height: 2 });
  });

  it('PNG・JPEG・WebP以外、壊れた寸法、上限超過をデコード前に拒否する', async () => {
    const service = new ImageImportService();
    await expect(service.prepare(new File(['GIF89a'], 'animated.gif'))).rejects.toMatchObject({
      reason: 'unsupported_format',
    });
    await expect(
      service.prepare(new File([arrayBuffer(pngHeader(0, 2))], 'empty.png')),
    ).rejects.toMatchObject({ reason: 'too_large' });
    await expect(
      service.prepare(new File([arrayBuffer(pngHeader(4_001, 4_000))], 'large.png')),
    ).rejects.toMatchObject({ reason: 'too_large' });
    await expect(
      service.prepare(
        new File([arrayBuffer(new Uint8Array(MAX_IMAGE_FILE_BYTES + 1))], 'large.bin'),
      ),
    ).rejects.toBeInstanceOf(ImageImportError);
    expect(MAX_IMAGE_PIXELS).toBe(16_000_000);
    expect(createImageBitmap).not.toHaveBeenCalled();
  });

  it('アニメーションPNGを検出する', async () => {
    const bytes = new Uint8Array(pngHeader(3, 2).length + 12);
    bytes.set(pngHeader(3, 2));
    const offset = pngHeader(3, 2).length;
    bytes.set([0, 0, 0, 0, 0x61, 0x63, 0x54, 0x4c, 0, 0, 0, 0], offset);
    const prepared = await new ImageImportService().prepare(
      new File([arrayBuffer(bytes)], 'animated.png'),
    );
    expect(prepared.animated).toBe(true);
  });
});

function pngHeader(width: number, height: number): Uint8Array {
  const bytes = new Uint8Array(33);
  bytes.set([137, 80, 78, 71, 13, 10, 26, 10, 0, 0, 0, 13, 73, 72, 68, 82]);
  writeU32Be(bytes, 16, width);
  writeU32Be(bytes, 20, height);
  bytes[24] = 8;
  bytes[25] = 6;
  bytes.set([0, 0, 0, 0], 29);
  return bytes;
}

function arrayBuffer(bytes: Uint8Array): ArrayBuffer {
  return bytes.slice().buffer as ArrayBuffer;
}

function writeU32Be(bytes: Uint8Array, offset: number, value: number): void {
  bytes[offset] = value >>> 24;
  bytes[offset + 1] = value >>> 16;
  bytes[offset + 2] = value >>> 8;
  bytes[offset + 3] = value;
}

function jpegHeader(width: number, height: number): Uint8Array {
  return new Uint8Array([
    0xff,
    0xd8,
    0xff,
    0xc0,
    0,
    17,
    8,
    (height >>> 8) & 0xff,
    height & 0xff,
    (width >>> 8) & 0xff,
    width & 0xff,
    3,
    1,
    0x11,
    0,
    2,
    0x11,
    0,
    3,
    0x11,
    0,
  ]);
}

function webpHeader(width: number, height: number): Uint8Array {
  const bytes = new Uint8Array(30);
  bytes.set([
    ...new TextEncoder().encode('RIFF'),
    22,
    0,
    0,
    0,
    ...new TextEncoder().encode('WEBP'),
  ]);
  bytes.set([...new TextEncoder().encode('VP8X'), 10, 0, 0, 0], 12);
  bytes[24] = (width - 1) & 0xff;
  bytes[25] = ((width - 1) >>> 8) & 0xff;
  bytes[26] = ((width - 1) >>> 16) & 0xff;
  bytes[27] = (height - 1) & 0xff;
  bytes[28] = ((height - 1) >>> 8) & 0xff;
  bytes[29] = ((height - 1) >>> 16) & 0xff;
  return bytes;
}
