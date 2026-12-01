import { TestBed } from '@angular/core/testing';
import { App } from './app';
describe('App', () => {
  it('displays the starting page', () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('新しいアプリ');
  });
});
