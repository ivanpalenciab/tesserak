import {
  Component,
  ElementRef,
  EventEmitter,
  HostListener,
  Input,
  OnDestroy,
  OnInit,
  Output,
  forwardRef,
  inject,
  signal,
} from '@angular/core';
import { ControlValueAccessor, NG_VALUE_ACCESSOR } from '@angular/forms';
import { Subject, Subscription, catchError, debounceTime, distinctUntilChanged, of, switchMap } from 'rxjs';

import { TercerosService } from '../../../features/terceros/terceros.service';
import { RolTercero, Tercero } from '../../../features/terceros/terceros.models';

@Component({
  selector: 'app-tercero-autocomplete',
  standalone: true,
  providers: [
    {
      provide: NG_VALUE_ACCESSOR,
      useExisting: forwardRef(() => TerceroAutocompleteComponent),
      multi: true,
    },
  ],
  template: `
    <div class="ac-wrap" [class.disabled]="disabled()">
      <div class="ac-input-box" [class.open]="abierto()">
        <input
          type="text"
          class="ac-input"
          [value]="texto()"
          [placeholder]="placeholder"
          [disabled]="disabled()"
          autocomplete="off"
          (focus)="onFocus()"
          (input)="onInput($any($event.target).value)"
          (keydown)="onKeydown($event)"
        />

        @if (cargando()) {
          <span class="ac-spinner" aria-hidden="true">…</span>
        } @else if (allowClear && (seleccionadoId() !== null || texto().length > 0) && !disabled()) {
          <button
            type="button"
            class="ac-clear"
            title="Limpiar selección"
            (mousedown)="$event.preventDefault()"
            (click)="limpiar()"
          >
            ×
          </button>
        }
      </div>

      @if (abierto() && !disabled()) {
        <div class="ac-dropdown" role="listbox">
          @if (emptyOptionLabel) {
            <button
              type="button"
              class="ac-option empty-opt"
              [class.active]="indiceActivo() === -1"
              (mousedown)="$event.preventDefault()"
              (click)="seleccionar(null)"
            >
              <span>{{ emptyOptionLabel }}</span>
            </button>
          }

          @if (cargando() && resultados().length === 0) {
            <div class="ac-empty">Buscando...</div>
          } @else if (resultados().length === 0) {
            <div class="ac-empty">No se encontraron resultados para "{{ texto() }}".</div>
          } @else {
            @for (item of resultados(); track item.id; let i = $index) {
              <button
                type="button"
                class="ac-option"
                [class.active]="indiceActivo() === i"
                [class.selected]="seleccionadoId() === extraerValor(item)"
                (mousedown)="$event.preventDefault()"
                (mouseenter)="indiceActivo.set(i)"
                (click)="seleccionar(item)"
              >
                <div class="ac-opt-main">
                  <strong class="ac-opt-name">{{ item.razon_social }}</strong>
                  <span class="ac-opt-id">{{ item.tipo_identificacion }} {{ item.numero_identificacion }}</span>
                </div>
                @if (item.email || item.telefono) {
                  <div class="ac-opt-sub">
                    {{ item.email || '' }}@if (item.email && item.telefono) { · }{{ item.telefono || '' }}
                  </div>
                }
              </button>
            }
          }
        </div>
      }
    </div>
  `,
  styles: `
    .ac-wrap {
      position: relative;
      width: 100%;
    }
    .ac-input-box {
      position: relative;
      display: flex;
      align-items: center;
    }
    .ac-input {
      width: 100%;
      padding: 0.5rem 2rem 0.5rem 0.68rem;
      border: 1px solid var(--border-color, #cbd5e1);
      border-radius: 8px;
      background: var(--bg-canvas, #fff);
      color: var(--text-primary, #0f172a);
      font-size: 0.875rem;
      line-height: 1.35;
      box-sizing: border-box;
      &:focus {
        outline: none;
        border-color: var(--accent, #2563eb);
        box-shadow: 0 0 0 2px rgba(37, 99, 235, 0.14);
      }
      &:disabled {
        opacity: 0.65;
        cursor: not-allowed;
      }
    }
    .ac-clear,
    .ac-spinner {
      position: absolute;
      right: 0.45rem;
      top: 50%;
      transform: translateY(-50%);
      font-size: 1.05rem;
      color: var(--text-secondary, #64748b);
    }
    .ac-clear {
      border: none;
      background: transparent;
      cursor: pointer;
      padding: 0.1rem 0.35rem;
      line-height: 1;
      border-radius: 4px;
      &:hover {
        color: var(--text-primary, #0f172a);
        background: rgba(148, 163, 184, 0.18);
      }
    }
    .ac-dropdown {
      position: absolute;
      left: 0;
      right: 0;
      top: calc(100% + 4px);
      max-height: 260px;
      overflow-y: auto;
      background: var(--bg-surface, #fff);
      border: 1px solid var(--border-color, #cbd5e1);
      border-radius: 10px;
      box-shadow: 0 12px 30px rgba(15, 23, 42, 0.16);
      z-index: 1400;
      padding: 0.25rem;
      display: flex;
      flex-direction: column;
      gap: 2px;
    }
    .ac-option {
      width: 100%;
      text-align: left;
      border: none;
      background: transparent;
      color: var(--text-primary, #0f172a);
      padding: 0.5rem 0.65rem;
      border-radius: 7px;
      cursor: pointer;
      display: flex;
      flex-direction: column;
      gap: 0.15rem;
      &.active,
      &:hover {
        background: rgba(37, 99, 235, 0.09);
      }
      &.selected {
        background: rgba(37, 99, 235, 0.14);
      }
      &.empty-opt {
        color: var(--text-secondary, #475569);
        font-size: 0.82rem;
        font-style: italic;
        border-bottom: 1px solid var(--border-color, #e2e8f0);
        border-radius: 7px 7px 0 0;
      }
    }
    .ac-opt-main {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 0.5rem;
    }
    .ac-opt-name {
      font-size: 0.85rem;
      font-weight: 600;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .ac-opt-id {
      flex-shrink: 0;
      font-size: 0.74rem;
      font-weight: 600;
      padding: 0.1rem 0.45rem;
      border-radius: 999px;
      background: var(--bg-canvas, #f1f5f9);
      color: var(--text-secondary, #334155);
      font-variant-numeric: tabular-nums;
    }
    .ac-opt-sub {
      font-size: 0.74rem;
      color: var(--text-secondary, #64748b);
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .ac-empty {
      padding: 0.75rem;
      text-align: center;
      font-size: 0.82rem;
      color: var(--text-secondary, #64748b);
    }
  `,
})
export class TerceroAutocompleteComponent implements ControlValueAccessor, OnInit, OnDestroy {
  private readonly tercerosSvc = inject(TercerosService);
  private readonly hostEl = inject(ElementRef<HTMLElement>);

  private static rolesCache: RolTercero[] | null = null;

  @Input() placeholder = 'Buscar por cédula, NIT o nombre...';
  @Input() rolCodigo: '' | 'CLIENTE' | 'PROVEEDOR' = '';
  @Input() valueField: 'id' | 'rol_id' = 'id';
  @Input() allowClear = true;
  @Input() emptyOptionLabel = '';
  @Input() preloaded: Tercero[] = [];

  @Output() terceroSelected = new EventEmitter<Tercero | null>();

  readonly texto = signal('');
  readonly abierto = signal(false);
  readonly cargando = signal(false);
  readonly disabled = signal(false);
  readonly seleccionadoId = signal<number | null>(null);
  readonly resultados = signal<Tercero[]>([]);
  readonly indiceActivo = signal(0);

  private rolIdResuelto: number | undefined;
  private seleccionadoObj: Tercero | null = null;
  private readonly search$ = new Subject<string>();
  private sub?: Subscription;

  private onChange: (val: number | null) => void = () => {};
  private onTouched: () => void = () => {};

  ngOnInit(): void {
    this.resolverRolSiAplica();

    this.sub = this.search$
      .pipe(
        debounceTime(220),
        distinctUntilChanged(),
        switchMap((term) => {
          this.cargando.set(true);
          return this.tercerosSvc
            .listar({
              activo: true,
              rol_id: this.rolIdResuelto,
              q: term.trim() || undefined,
              page: 1,
              page_size: 20,
            })
            .pipe(catchError(() => of({ data: [] as Tercero[], page: 1, page_size: 20, total: 0 })));
        }),
      )
      .subscribe((res) => {
        this.resultados.set(res.data ?? []);
        this.indiceActivo.set(0);
        this.cargando.set(false);
      });
  }

  ngOnDestroy(): void {
    this.sub?.unsubscribe();
  }

  @HostListener('document:click', ['$event'])
  onDocumentClick(ev: MouseEvent): void {
    if (!this.hostEl.nativeElement.contains(ev.target as Node)) {
      this.cerrarYRestaurar();
    }
  }

  // ControlValueAccessor
  writeValue(value: number | string | null | undefined): void {
    const num = value !== null && value !== undefined && value !== '' && Number(value) > 0 ? Number(value) : null;
    this.seleccionadoId.set(num);

    if (num === null) {
      this.seleccionadoObj = null;
      this.texto.set('');
      return;
    }

    const fromCache =
      (this.seleccionadoObj && this.extraerValor(this.seleccionadoObj) === num ? this.seleccionadoObj : null) ??
      this.resultados().find((t) => this.extraerValor(t) === num) ??
      this.preloaded.find((t) => this.extraerValor(t) === num) ??
      null;

    if (fromCache) {
      this.seleccionadoObj = fromCache;
      this.texto.set(this.formatearEtiqueta(fromCache));
      return;
    }

    if (this.valueField === 'rol_id') {
      // Buscar en el listado por rol para resolver la etiqueta cuando viene un tercero_empresa_rol_id
      this.tercerosSvc
        .listar({ activo: true, rol_id: this.rolIdResuelto, page: 1, page_size: 100 })
        .pipe(catchError(() => of({ data: [] as Tercero[], page: 1, page_size: 100, total: 0 })))
        .subscribe((res) => {
          const found = (res.data ?? []).find((t) => this.extraerValor(t) === num);
          if (found && this.seleccionadoId() === num) {
            this.seleccionadoObj = found;
            this.texto.set(this.formatearEtiqueta(found));
          }
        });
      return;
    }

    this.tercerosSvc
      .obtener(num)
      .pipe(catchError(() => of(null)))
      .subscribe((t) => {
        if (t && this.seleccionadoId() === num) {
          this.seleccionadoObj = t;
          this.texto.set(this.formatearEtiqueta(t));
        }
      });
  }

  registerOnChange(fn: (val: number | null) => void): void {
    this.onChange = fn;
  }

  registerOnTouched(fn: () => void): void {
    this.onTouched = fn;
  }

  setDisabledState(isDisabled: boolean): void {
    this.disabled.set(isDisabled);
  }

  onFocus(): void {
    if (this.disabled()) return;
    this.abierto.set(true);
    // Cargar primeros resultados si aún está vacío
    if (this.resultados().length === 0) {
      this.dispararBusqueda('');
    }
  }

  onInput(val: string): void {
    this.texto.set(val);
    this.abierto.set(true);
    this.search$.next(val);
  }

  onKeydown(ev: KeyboardEvent): void {
    if (!this.abierto()) {
      if (ev.key === 'ArrowDown' || ev.key === 'Enter') {
        this.onFocus();
      }
      return;
    }
    const list = this.resultados();
    if (ev.key === 'ArrowDown') {
      ev.preventDefault();
      this.indiceActivo.update((i) => Math.min(list.length - 1, i + 1));
    } else if (ev.key === 'ArrowUp') {
      ev.preventDefault();
      this.indiceActivo.update((i) => Math.max(this.emptyOptionLabel ? -1 : 0, i - 1));
    } else if (ev.key === 'Enter') {
      ev.preventDefault();
      const idx = this.indiceActivo();
      if (idx === -1 && this.emptyOptionLabel) {
        this.seleccionar(null);
      } else if (list[idx]) {
        this.seleccionar(list[idx]);
      }
    } else if (ev.key === 'Escape') {
      this.cerrarYRestaurar();
    }
  }

  seleccionar(item: Tercero | null): void {
    const valor = item ? this.extraerValor(item) : null;
    this.seleccionadoObj = item;
    this.seleccionadoId.set(valor);
    this.texto.set(item ? this.formatearEtiqueta(item) : '');
    this.abierto.set(false);
    this.onChange(valor);
    this.onTouched();
    this.terceroSelected.emit(item);
  }

  extraerValor(t: Tercero): number | null {
    if (this.valueField === 'rol_id') {
      const roles = t.roles ?? [];
      const match = this.rolCodigo
        ? roles.find((r) => (r.codigo ?? '').toUpperCase() === this.rolCodigo)
        : roles[0];
      return match?.tercero_rol_id ?? null;
    }
    return t.id;
  }

  limpiar(): void {
    this.seleccionar(null);
    this.dispararBusqueda('');
  }

  private cerrarYRestaurar(): void {
    if (!this.abierto()) return;
    this.abierto.set(false);
    this.onTouched();
    if (this.seleccionadoObj) {
      this.texto.set(this.formatearEtiqueta(this.seleccionadoObj));
    } else if (this.seleccionadoId() === null) {
      this.texto.set('');
    }
  }

  private dispararBusqueda(term: string): void {
    this.cargando.set(true);
    this.tercerosSvc
      .listar({
        activo: true,
        rol_id: this.rolIdResuelto,
        q: term.trim() || undefined,
        page: 1,
        page_size: 20,
      })
      .pipe(catchError(() => of({ data: [] as Tercero[], page: 1, page_size: 20, total: 0 })))
      .subscribe((res) => {
        this.resultados.set(res.data ?? []);
        this.indiceActivo.set(0);
        this.cargando.set(false);
      });
  }

  private resolverRolSiAplica(): void {
    if (!this.rolCodigo) return;
    const aplicar = (roles: RolTercero[]) => {
      const r = roles.find((x) => x.codigo.toUpperCase() === this.rolCodigo);
      this.rolIdResuelto = r?.id;
    };
    if (TerceroAutocompleteComponent.rolesCache) {
      aplicar(TerceroAutocompleteComponent.rolesCache);
      return;
    }
    this.tercerosSvc
      .listarRoles(true)
      .pipe(catchError(() => of([] as RolTercero[])))
      .subscribe((roles) => {
        TerceroAutocompleteComponent.rolesCache = roles;
        aplicar(roles);
      });
  }

  private formatearEtiqueta(t: Tercero): string {
    return `${t.razon_social} (${t.tipo_identificacion} ${t.numero_identificacion})`;
  }
}
