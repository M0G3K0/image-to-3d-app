import { GridHelper, LineSegments, Mesh, MeshStandardMaterial } from 'three';
import { ThreeMeshScene } from './three-mesh-scene';

const testObj = `
o colored-triangle
v 0 0 0 1 0 0
v 1 0 0 0 1 0
v 0 1 0 0 0 1
f 1 2 3
`;

describe('ThreeMeshScene', () => {
  it('単色陰影を初期表示にし、2種類のワイヤー表示へ切り替える', () => {
    const viewport = new ThreeMeshScene();
    viewport.loadObj(testObj);
    const mesh = findMesh(viewport);
    const wires = viewport.scene.children.filter((child) => child.name === 'mesh-wireframe');

    expect(viewport.displayMode).toBe('shaded');
    expect(mesh).toBeDefined();
    expect(mesh?.material).toBeInstanceOf(MeshStandardMaterial);
    expect((mesh?.material as MeshStandardMaterial).color.getHex()).toBe(0xb8c1ca);
    expect((mesh?.material as MeshStandardMaterial).vertexColors).toBe(false);
    expect(mesh?.visible).toBe(true);
    expect(wires).toHaveLength(1);
    expect(wires[0].visible).toBe(false);

    viewport.setDisplayMode('shaded-wire');
    expect(mesh?.visible).toBe(true);
    expect(wires[0].visible).toBe(true);

    viewport.setDisplayMode('wire-only');
    expect(mesh?.visible).toBe(false);
    expect(wires[0].visible).toBe(true);
    viewport.dispose();
  });

  it('参照グリッドだけを切り替え、メッシュを移動・変形しない', () => {
    const viewport = new ThreeMeshScene();
    viewport.loadObj(testObj);
    const mesh = findMesh(viewport);
    const grid = viewport.scene.children.find(
      (child): child is GridHelper => child instanceof GridHelper,
    );
    const position = mesh?.geometry.getAttribute('position');
    const verticesBefore = Array.from(position?.array ?? []);
    const modelPositionBefore = mesh?.position.toArray();
    const modelMatrixBefore = mesh?.matrix.elements.slice();

    expect(grid?.visible).toBe(true);
    viewport.setGridVisible(false);
    expect(grid?.visible).toBe(false);
    viewport.setGridVisible(true);
    expect(grid?.visible).toBe(true);
    expect(mesh?.position.toArray()).toEqual(modelPositionBefore);
    expect(mesh?.matrix.elements).toEqual(modelMatrixBefore);
    expect(Array.from(mesh?.geometry.getAttribute('position').array ?? [])).toEqual(verticesBefore);
    expect(viewport.scene.children.some((child) => child instanceof LineSegments)).toBe(true);
    viewport.dispose();
  });

  it('表示できる面がないOBJを拒否する', () => {
    const viewport = new ThreeMeshScene();

    expect(() => viewport.loadObj('v 0 0 0\n')).toThrow('OBJに表示可能な面がありません。');
    viewport.dispose();
  });
});

function findMesh(viewport: ThreeMeshScene): Mesh | undefined {
  let found: Mesh | undefined;
  viewport.scene.traverse((object) => {
    if (object instanceof Mesh) found = object;
  });
  return found;
}
