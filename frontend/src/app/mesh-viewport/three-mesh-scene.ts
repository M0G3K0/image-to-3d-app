import {
  AmbientLight,
  Box3,
  Camera,
  Color,
  DirectionalLight,
  GridHelper,
  Group,
  LineBasicMaterial,
  LineSegments,
  LessEqualDepth,
  Mesh,
  MeshStandardMaterial,
  OrthographicCamera,
  PerspectiveCamera,
  Scene,
  Sphere,
  Spherical,
  Vector3,
  WireframeGeometry,
} from 'three';
import { OBJLoader } from 'three/addons/loaders/OBJLoader.js';

export type MeshDisplayMode = 'shaded' | 'shaded-wire' | 'wire-only';
export type CameraProjection = 'perspective' | 'orthographic';
export type FixedView = 'front' | 'back' | 'left' | 'right' | 'top' | 'bottom';

const INITIAL_HOME_DIRECTION = new Vector3(1, 0.75, 1).normalize();
const ROTATION_RADIANS_PER_PIXEL = 0.005;
const WHEEL_ZOOM_FACTOR = 0.001;
const FIT_MARGIN = 1.2;

/** Owns all Three.js state for one viewport; the source mesh is never repositioned. */
export class ThreeMeshScene {
  readonly scene = new Scene();
  private readonly perspectiveCamera = new PerspectiveCamera(40, 1, 0.01, 1000);
  private readonly orthographicCamera = new OrthographicCamera(-1, 1, 1, -1, 0.01, 1000);
  readonly grid: GridHelper;
  readonly displayMaterial = new MeshStandardMaterial({
    color: 0xb8c1ca,
    roughness: 0.82,
    metalness: 0,
  });
  private readonly ambient = new AmbientLight(0xffffff, 1.2);
  private readonly keyLight = new DirectionalLight(0xffffff, 2.2);
  private readonly wireMaterial = new LineBasicMaterial({
    color: 0x161b22,
    depthFunc: LessEqualDepth,
    depthWrite: false,
  });
  private meshRoot: Group | null = null;
  private meshes: Mesh[] = [];
  private wires: LineSegments[] = [];
  private currentDisplayMode: MeshDisplayMode = 'shaded';
  private currentProjection: CameraProjection = 'perspective';
  private viewportWidth = 1;
  private viewportHeight = 1;
  private orthographicHalfHeight = 1;
  private distanceFromTarget = 1;
  private targetPoint = new Vector3();
  private viewDirection = INITIAL_HOME_DIRECTION.clone();
  private viewUp = new Vector3(0, 1, 0);
  private homeDirection = INITIAL_HOME_DIRECTION.clone();
  private modelBounds: Sphere | null = null;

  get camera(): Camera {
    return this.currentProjection === 'perspective'
      ? this.perspectiveCamera
      : this.orthographicCamera;
  }

  get projection(): CameraProjection {
    return this.currentProjection;
  }

  get target(): Vector3 {
    return this.targetPoint.clone();
  }

  get cameraDistance(): number {
    return this.distanceFromTarget;
  }

  constructor() {
    this.scene.background = new Color(0x20262e);
    this.camera.up.set(0, 1, 0);
    // Temporary display values only; the TS leaves grid defaults and spacing for later visual review.
    this.grid = new GridHelper(10, 10, 0x76808a, 0x424a53);
    this.grid.name = 'reference-grid';
    this.scene.add(this.grid, this.ambient, this.keyLight);
    this.keyLight.position.set(4, 8, 6);
  }

  get displayMode(): MeshDisplayMode {
    return this.currentDisplayMode;
  }

  loadObj(source: string): void {
    this.clearMesh();
    const parsed = new OBJLoader().parse(source);
    parsed.updateMatrixWorld(true);

    const meshes: Mesh[] = [];
    parsed.traverse((object) => {
      if (!(object instanceof Mesh)) return;
      if (!object.geometry.getAttribute('normal')) object.geometry.computeVertexNormals();
      disposeMaterial(object.material);
      object.material = this.displayMaterial;
      meshes.push(object);
    });

    if (meshes.length === 0) throw new Error('OBJに表示可能な面がありません。');
    this.scene.add(parsed);
    this.meshRoot = parsed;
    this.meshes = meshes;
    this.wires = meshes.map((mesh) => {
      const geometry = new WireframeGeometry(mesh.geometry);
      geometry.applyMatrix4(mesh.matrixWorld);
      const wire = new LineSegments(geometry, this.wireMaterial);
      wire.name = 'mesh-wireframe';
      this.scene.add(wire);
      return wire;
    });

    this.frameObject(parsed);
    this.setDisplayMode(this.currentDisplayMode);
  }

  setDisplayMode(mode: MeshDisplayMode): void {
    this.currentDisplayMode = mode;
    for (const mesh of this.meshes) mesh.visible = mode !== 'wire-only';
    for (const wire of this.wires) wire.visible = mode !== 'shaded';
  }

  setGridVisible(visible: boolean): void {
    this.grid.visible = visible;
  }

  setViewportSize(width: number, height: number): void {
    this.viewportWidth = Math.max(width, 1);
    this.viewportHeight = Math.max(height, 1);
    const aspect = this.viewportWidth / this.viewportHeight;
    this.perspectiveCamera.aspect = aspect;
    this.perspectiveCamera.updateProjectionMatrix();
    this.updateOrthographicFrustum();
  }

  setProjection(projection: CameraProjection): void {
    if (projection === this.currentProjection) return;

    if (projection === 'orthographic') {
      this.orthographicHalfHeight = Math.max(
        this.cameraDistance * Math.tan((this.perspectiveCamera.fov * Math.PI) / 360),
        0.001,
      );
      this.orthographicCamera.zoom = 1;
      this.currentProjection = projection;
      this.updateOrthographicFrustum();
    } else {
      const visibleHalfHeight = this.orthographicHalfHeight / this.orthographicCamera.zoom;
      this.currentProjection = projection;
      this.setCameraDistance(
        visibleHalfHeight / Math.tan((this.perspectiveCamera.fov * Math.PI) / 360),
      );
      this.perspectiveCamera.updateProjectionMatrix();
    }

    this.syncCamera();
  }

  setFixedView(view: FixedView): void {
    const directions: Record<FixedView, Vector3> = {
      front: new Vector3(0, 0, -1),
      back: new Vector3(0, 0, 1),
      left: new Vector3(-1, 0, 0),
      right: new Vector3(1, 0, 0),
      top: new Vector3(0, 1, 0),
      bottom: new Vector3(0, -1, 0),
    };
    this.viewDirection.copy(directions[view]);
    this.viewUp.set(0, 1, 0);
    if (view === 'top') this.viewUp.set(0, 0, 1);
    if (view === 'bottom') this.viewUp.set(0, 0, -1);
    this.syncCamera();
  }

  fitView(): void {
    if (!this.modelBounds) return;
    this.targetPoint.copy(this.modelBounds.center);

    if (this.currentProjection === 'perspective') {
      const verticalHalfFov = Math.tan((this.perspectiveCamera.fov * Math.PI) / 360);
      const limitingHalfFov = Math.atan(
        Math.min(verticalHalfFov, verticalHalfFov * this.perspectiveCamera.aspect),
      );
      this.setCameraDistance((this.modelBounds.radius * FIT_MARGIN) / Math.sin(limitingHalfFov));
    } else {
      const aspect = this.viewportWidth / this.viewportHeight;
      this.orthographicHalfHeight = (this.modelBounds.radius * FIT_MARGIN) / Math.min(1, aspect);
      this.orthographicCamera.zoom = 1;
      this.updateOrthographicFrustum();
    }

    this.syncCamera();
  }

  setHomeView(): void {
    if (!this.modelBounds) return;
    this.targetPoint.copy(this.modelBounds.center);
    this.viewDirection.copy(this.homeDirection);
    this.viewUp.set(0, 1, 0);
    this.fitView();
  }

  rotate(deltaX: number, deltaY: number): void {
    const spherical = new Spherical().setFromVector3(this.directionFromTargetToCamera());
    spherical.theta -= deltaX * ROTATION_RADIANS_PER_PIXEL;
    spherical.phi -= deltaY * ROTATION_RADIANS_PER_PIXEL;
    spherical.makeSafe();
    this.viewDirection.setFromSpherical(spherical).normalize();
    this.viewUp.set(0, 1, 0);
    this.syncCamera();
  }

  pan(deltaX: number, deltaY: number): void {
    this.camera.updateMatrixWorld(true);
    const right = new Vector3().setFromMatrixColumn(this.camera.matrixWorld, 0).normalize();
    const up = new Vector3().setFromMatrixColumn(this.camera.matrixWorld, 1).normalize();
    const visibleHeight =
      this.currentProjection === 'perspective'
        ? this.cameraDistance * 2 * Math.tan((this.perspectiveCamera.fov * Math.PI) / 360)
        : (this.orthographicHalfHeight * 2) / this.orthographicCamera.zoom;
    const worldUnitsPerPixel = visibleHeight / this.viewportHeight;

    this.targetPoint
      .addScaledVector(right, -deltaX * worldUnitsPerPixel)
      .addScaledVector(up, deltaY * worldUnitsPerPixel);
    this.syncCamera();
  }

  zoom(deltaY: number): void {
    const scale = Math.exp(deltaY * WHEEL_ZOOM_FACTOR);
    if (this.currentProjection === 'perspective') {
      const minimumDistance = Math.max((this.modelBounds?.radius ?? 1) * 0.05, 0.001);
      const maximumDistance = Math.max((this.modelBounds?.radius ?? 1) * 100, minimumDistance);
      this.setCameraDistance(
        Math.min(Math.max(this.cameraDistance * scale, minimumDistance), maximumDistance),
      );
    } else {
      this.orthographicCamera.zoom = Math.min(
        Math.max(this.orthographicCamera.zoom / scale, 0.05),
        100,
      );
      this.orthographicCamera.updateProjectionMatrix();
    }
    this.syncCamera();
  }

  clearMesh(): void {
    if (this.meshRoot) {
      this.scene.remove(this.meshRoot);
      this.meshRoot.traverse((object) => {
        if (object instanceof Mesh) object.geometry.dispose();
      });
    }
    for (const wire of this.wires) {
      this.scene.remove(wire);
      wire.geometry.dispose();
    }
    this.meshRoot = null;
    this.meshes = [];
    this.wires = [];
  }

  dispose(): void {
    this.clearMesh();
    this.grid.geometry.dispose();
    disposeMaterial(this.grid.material);
    this.displayMaterial.dispose();
    this.wireMaterial.dispose();
  }

  private frameObject(object: Group): void {
    const bounds = new Box3().setFromObject(object);
    if (bounds.isEmpty()) throw new Error('OBJの範囲を確認できません。');
    const coordinates = [
      bounds.min.x,
      bounds.min.y,
      bounds.min.z,
      bounds.max.x,
      bounds.max.y,
      bounds.max.z,
    ];
    if (!coordinates.every(Number.isFinite)) throw new Error('OBJの座標が有限値ではありません。');

    const sphere = bounds.getBoundingSphere(new Sphere());
    if (!Number.isFinite(sphere.radius) || sphere.radius <= 0) {
      throw new Error('OBJの表示範囲を計算できません。');
    }
    this.modelBounds = sphere;
    const near = Math.max(sphere.radius / 1000, 0.001);
    const far = Math.max(sphere.radius * 110, 10);
    this.perspectiveCamera.near = near;
    this.perspectiveCamera.far = far;
    this.orthographicCamera.near = near;
    this.orthographicCamera.far = far;
    this.perspectiveCamera.updateProjectionMatrix();
    this.orthographicCamera.updateProjectionMatrix();
    this.targetPoint.copy(sphere.center);
    this.homeDirection.copy(INITIAL_HOME_DIRECTION);
    this.viewDirection.copy(this.homeDirection);
    this.viewUp.set(0, 1, 0);
    this.setCameraDistance(sphere.radius * 2.8);
    this.fitView();
  }

  private setCameraDistance(distance: number): void {
    this.distanceFromTarget = Math.max(distance, 0.001);
    const position = this.targetPoint
      .clone()
      .addScaledVector(this.viewDirection, this.distanceFromTarget);
    this.perspectiveCamera.position.copy(position);
    this.orthographicCamera.position.copy(position);
  }

  private directionFromTargetToCamera(): Vector3 {
    return this.camera.position.clone().sub(this.targetPoint).normalize();
  }

  private updateOrthographicFrustum(): void {
    const halfWidth = this.orthographicHalfHeight * (this.viewportWidth / this.viewportHeight);
    this.orthographicCamera.left = -halfWidth;
    this.orthographicCamera.right = halfWidth;
    this.orthographicCamera.top = this.orthographicHalfHeight;
    this.orthographicCamera.bottom = -this.orthographicHalfHeight;
    this.orthographicCamera.updateProjectionMatrix();
  }

  private syncCamera(): void {
    this.viewDirection.normalize();
    const position = this.targetPoint
      .clone()
      .addScaledVector(this.viewDirection, this.cameraDistance);
    for (const camera of [this.perspectiveCamera, this.orthographicCamera]) {
      camera.position.copy(position);
      camera.up.copy(this.viewUp);
      camera.lookAt(this.targetPoint);
      camera.updateMatrixWorld(true);
    }
  }
}

function disposeMaterial(material: Mesh['material'] | GridHelper['material']): void {
  if (Array.isArray(material)) material.forEach((entry) => entry.dispose());
  else material.dispose();
}
