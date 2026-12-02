import { Component, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { NavigationEnd, Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { filter } from 'rxjs';

import { AuthService } from '../../core/auth/auth.service';

interface NavSubItem {
  label: string;
  route?: string;
  badge?: string;
  disabled?: boolean;
}

interface NavItem {
  label: string;
  route?: string;
  icon: string;
  badge?: string;
  disabled?: boolean;
  permission?: 'admin' | 'admin_only' | 'crm' | 'ventas' | 'compras' | 'terceros' | 'operacion';
  moduleCode?: string;
  children?: NavSubItem[];
}

interface NavSection {
  title: string;
  items: NavItem[];
}

@Component({
  selector: 'app-main-layout',
  standalone: true,
  imports: [RouterOutlet, RouterLink, RouterLinkActive],
  templateUrl: './main-layout.html',
  styleUrl: './main-layout.scss',
})
export class MainLayoutComponent {
  private readonly auth = inject(AuthService);
  private readonly router = inject(Router);

  readonly usuario = this.auth.usuario;
  readonly mobileMenuOpen = signal(false);
  readonly currentUrl = signal(this.router.url);
  readonly expandedMenus = signal<Record<string, boolean>>({});

  readonly iniciales = computed(() => {
    const u = this.usuario();
    if (!u) return 'TS';
    const n = u.nombres?.trim().charAt(0) ?? '';
    const a = u.apellidos?.trim().charAt(0) ?? '';
    return (n + a).toUpperCase() || 'TS';
  });

  readonly navSections: NavSection[] = [
    {
      title: 'Principal',
      items: [{ label: 'Inicio', route: '/dashboard', icon: 'home' }],
    },
    {
      title: 'Comercial',
      items: [
        {
          label: 'CRM',
          icon: 'crm',
          permission: 'crm',
          moduleCode: 'CRM',
          children: [
            { label: 'Resumen comercial', route: '/crm/resumen' },
            { label: 'Leads', route: '/crm/leads' },
            { label: 'Empresas y contactos', route: '/crm/empresas-contactos' },
            { label: 'Oportunidades', route: '/crm/oportunidades' },
            { label: 'Pipeline comercial', route: '/crm/pipeline' },
            { label: 'Actividades', route: '/crm/actividades' },
            { label: 'Campañas', route: '/crm/campanas' },
            { label: 'Configuración', route: '/crm/configuracion' },
          ],
        },
        { label: 'Ventas', route: '/ventas', icon: 'sales', permission: 'ventas', moduleCode: 'VENTAS' },
        { label: 'Entregas', route: '/entregas', icon: 'inventory', permission: 'ventas', moduleCode: 'VENTAS' },
        { label: 'Lealtad', route: '/lealtad', icon: 'loyalty', permission: 'operacion', moduleCode: 'LEALTAD' },
      ],
    },
    {
      title: 'Operación',
      items: [
        { label: 'Terceros', route: '/terceros', icon: 'contacts', permission: 'terceros', moduleCode: 'TERCEROS' },
        {
          label: 'Productos',
          icon: 'products',
          permission: 'operacion',
          moduleCode: 'PRODUCTOS',
          children: [
            { label: 'Catálogo', route: '/productos/catalogo' },
            { label: 'Categorías', route: '/productos/categorias' },
            { label: 'Listas de precios', route: '/productos/listas-precios' },
            { label: 'Configuración', route: '/productos/configuracion' },
          ],
        },
        { label: 'Compras', route: '/compras', icon: 'purchases', permission: 'compras', moduleCode: 'COMPRAS' },
        { label: 'Inventario', route: '/inventario', icon: 'inventory', permission: 'operacion', moduleCode: 'INVENTARIO' },
      ],
    },
    {
      title: 'Administración',
      items: [
        { label: 'Gestión de empresa', route: '/gestion-empresa', icon: 'company', permission: 'admin' },
        { label: 'Planes de lealtad', route: '/administracion/planes-lealtad', icon: 'loyalty', permission: 'admin_only', moduleCode: 'LEALTAD' },
        { label: 'Usuarios', route: '/usuarios', icon: 'users', permission: 'operacion' },
      ],
    },
  ];

  readonly visibleNavSections = computed<NavSection[]>(() => {
    const canAdmin = this.auth.puedeAdministrarUsuarios();
    const isAdminOnly = this.auth.esAdministrador();
    const canCRM = this.auth.puedeAccederCRM();
    const canVentas = this.auth.puedeAccederVentas();
    const canCompras = this.auth.puedeAccederCompras();
    const canTerceros = this.auth.puedeAccederTerceros();
    const canOperacion = this.auth.puedeAccederOperacion();

    return this.navSections
      .map((section) => ({
        ...section,
        items: section.items.filter((item) => {
          if (item.moduleCode && !this.auth.tieneModuloActivo(item.moduleCode)) {
            return false;
          }
          switch (item.permission) {
            case 'admin':
              return canAdmin;
            case 'admin_only':
              return isAdminOnly;
            case 'crm':
              return canCRM;
            case 'ventas':
              return canVentas;
            case 'compras':
              return canCompras;
            case 'terceros':
              return canTerceros;
            case 'operacion':
              return canOperacion;
            default:
              return true;
          }
        }),
      }))
      .filter((section) => section.items.length > 0);
  });

  constructor() {
    this.syncExpandedWithUrl(this.router.url);

    this.router.events
      .pipe(
        filter((event): event is NavigationEnd => event instanceof NavigationEnd),
        takeUntilDestroyed(),
      )
      .subscribe((event) => {
        this.currentUrl.set(event.urlAfterRedirects);
        this.syncExpandedWithUrl(event.urlAfterRedirects);
      });
  }

  toggleSubmenu(label: string): void {
    this.expandedMenus.update((state) => ({
      ...state,
      [label]: !state[label],
    }));
  }

  isSubmenuOpen(label: string): boolean {
    return !!this.expandedMenus()[label];
  }

  isGroupActive(item: NavItem): boolean {
    if (!item.children?.length) return false;
    const url = this.currentUrl();
    return item.children.some((child) => !!child.route && url.startsWith(child.route));
  }

  toggleMobileMenu(): void {
    this.mobileMenuOpen.update((v) => !v);
  }

  closeMobileMenu(): void {
    this.mobileMenuOpen.set(false);
  }

  logout(): void {
    this.auth.logout();
  }

  private syncExpandedWithUrl(url: string): void {
    for (const section of this.navSections) {
      for (const item of section.items) {
        if (item.children?.some((child) => !!child.route && url.startsWith(child.route))) {
          this.expandedMenus.update((state) =>
            state[item.label] ? state : { ...state, [item.label]: true },
          );
        }
      }
    }
  }
}
