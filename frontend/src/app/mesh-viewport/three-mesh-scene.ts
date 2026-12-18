import {
  AmbientLight,
  Box3,
  Color,
  DirectionalLight,
  GridHelper,
  Group,
  LineBasicMaterial,
  LineSegments,
  LessEqualDepth,
  Mesh,
  MeshStandardMaterial,
  PerspectiveCamera,
  Scene,
  Sphere,
  Vector3,
  WireframeGeometry,
} from 'three';
import { OBJLoader } from 'three/addons/loaders/OBJLoader.js';

export type MeshDisplayMode = 'shaded' | 'shaded-wire' | 'wire-only';

/** Owns all Three.js state for one viewport; the source mesh is never repositioned. */
export class ThreeMeshScene {
  readonly scene = new Scene();
  readonly camera = new PerspectiveCamera(40, 1, 0.01, 1000);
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
    const direction = new Vector3(1, 0.75, 1).normalize();
    this.camera.position.copy(sphere.center).addScaledVector(direction, sphere.radius * 2.8);
    this.camera.near = Math.max(sphere.radius / 1000, 0.001);
    this.camera.far = Math.max(sphere.radius * 100, 10);
    this.camera.lookAt(sphere.center);
    this.camera.updateProjectionMatrix();
  }
}

function disposeMaterial(material: Mesh['material'] | GridHelper['material']): void {
  if (Array.isArray(material)) material.forEach((entry) => entry.dispose());
  else material.dispose();
}
