import { Injectable } from '@angular/core';
import { Camera, Scene, WebGLRenderer } from 'three';

@Injectable({ providedIn: 'root' })
export class ThreeViewportRendererFactory {
  create(canvas: HTMLCanvasElement): WebGLRenderer {
    return new WebGLRenderer({ canvas, antialias: true, alpha: false });
  }
}

export interface ViewportRenderer {
  setPixelRatio(value: number): void;
  setSize(width: number, height: number, updateStyle?: boolean): void;
  setAnimationLoop(callback: ((time: number) => void) | null): void;
  render(scene: Scene, camera: Camera): void;
  dispose(): void;
}
