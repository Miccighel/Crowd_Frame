import { Injectable } from '@angular/core';

@Injectable({
  providedIn: 'root'
})

export class LocalStorageService {

  private memory?: Map<string, string>;

  public useMemory(): void {
    this.memory = new Map();
  }

  public keys(): string[] {
    return this.memory ? [...this.memory.keys()] : Object.keys(localStorage);
  }

  public setItem(key: string, value: string) {
    if (this.memory) this.memory.set(key, value);
    else localStorage.setItem(key, value);
  }

  public getItem(key: string){
    return this.memory ? this.memory.get(key) ?? null : localStorage.getItem(key);
  }

  public removeItem(key:string) {
    if (this.memory) this.memory.delete(key);
    else localStorage.removeItem(key);
  }

  public clear(){
    if (this.memory) this.memory.clear();
    else localStorage.clear();
  }

}
