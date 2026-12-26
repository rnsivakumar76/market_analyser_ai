import { Injectable, inject, signal } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { CanMatchFn, Router } from '@angular/router';
import { Observable, catchError, map, of, shareReplay, tap } from 'rxjs';
import { environment } from '../../environments/environment';
import type { OptionalFeatures } from './market-analyzer.service';

@Injectable({ providedIn: 'root' })
export class OptionalFeaturesService {
  private http = inject(HttpClient);
  private request?: Observable<OptionalFeatures>;
  readonly flags = signal<OptionalFeatures>({ scanner: false, policies: false, alerts: false, journal: false });

  load(): Observable<OptionalFeatures> {
    return this.request ??= this.http.get<OptionalFeatures>(`${environment.apiUrl}/features`).pipe(
      map(flags => ({ scanner: flags?.scanner === true, policies: flags?.policies === true,
        alerts: flags?.alerts === true, journal: flags?.journal === true })),
      tap(flags => this.flags.set(flags)),
      catchError(() => of(this.flags())),
      shareReplay(1),
    );
  }
}

export const optionalFeatureGuard: CanMatchFn = route => {
  const features = inject(OptionalFeaturesService);
  const router = inject(Router);
  const name = route.data?.['optionalFeature'] as keyof OptionalFeatures;
  return features.load().pipe(map(flags => flags[name] === true ? true : router.createUrlTree(['/'])));
};
