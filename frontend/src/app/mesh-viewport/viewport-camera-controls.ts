import { ThreeMeshScene } from './three-mesh-scene';

type DragAction = 'rotate' | 'pan';

/** Routes pointer and wheel input from one viewport without intercepting the rest of the page. */
export class ViewportCameraControls {
  private activePointerId: number | null = null;
  private action: DragAction | null = null;
  private lastX = 0;
  private lastY = 0;

  private readonly handlePointerDown = (event: PointerEvent): void => {
    if (!this.canControl() || event.button < 0 || event.button > 2) return;

    if (event.button === 0 || event.button === 1) {
      this.action = event.button === 1 && event.shiftKey ? 'pan' : 'rotate';
    } else {
      this.action = 'pan';
    }
    this.activePointerId = event.pointerId;
    this.lastX = event.clientX;
    this.lastY = event.clientY;
    event.preventDefault();
    if (this.element.setPointerCapture) this.element.setPointerCapture(event.pointerId);
  };

  private readonly handlePointerMove = (event: PointerEvent): void => {
    if (event.pointerId !== this.activePointerId || !this.action || !this.canControl()) return;
    const deltaX = event.clientX - this.lastX;
    const deltaY = event.clientY - this.lastY;
    this.lastX = event.clientX;
    this.lastY = event.clientY;

    if (this.action === 'rotate') this.scene.rotate(deltaX, deltaY);
    else this.scene.pan(deltaX, deltaY);
    event.preventDefault();
    this.render();
  };

  private readonly endPointer = (event: PointerEvent): void => {
    if (event.pointerId !== this.activePointerId) return;
    this.action = null;
    this.activePointerId = null;
  };

  private readonly handleWheel = (event: WheelEvent): void => {
    if (!this.canControl()) return;
    const delta =
      event.deltaMode === WheelEvent.DOM_DELTA_LINE
        ? event.deltaY * 16
        : event.deltaMode === WheelEvent.DOM_DELTA_PAGE
          ? event.deltaY * Math.max(this.element.clientHeight, 1)
          : event.deltaY;
    this.scene.zoom(delta);
    event.preventDefault();
    this.render();
  };

  private readonly handleContextMenu = (event: MouseEvent): void => {
    if (this.canControl()) event.preventDefault();
  };

  constructor(
    private readonly element: HTMLElement,
    private readonly scene: ThreeMeshScene,
    private readonly canControl: () => boolean,
    private readonly render: () => void,
  ) {
    element.addEventListener('pointerdown', this.handlePointerDown);
    element.addEventListener('pointermove', this.handlePointerMove);
    element.addEventListener('pointerup', this.endPointer);
    element.addEventListener('pointercancel', this.endPointer);
    element.addEventListener('wheel', this.handleWheel, { passive: false });
    element.addEventListener('contextmenu', this.handleContextMenu);
  }

  dispose(): void {
    this.element.removeEventListener('pointerdown', this.handlePointerDown);
    this.element.removeEventListener('pointermove', this.handlePointerMove);
    this.element.removeEventListener('pointerup', this.endPointer);
    this.element.removeEventListener('pointercancel', this.endPointer);
    this.element.removeEventListener('wheel', this.handleWheel);
    this.element.removeEventListener('contextmenu', this.handleContextMenu);
    this.action = null;
    this.activePointerId = null;
  }
}
