import { existsSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import type { Device } from '@/types/rack';
import { getDeviceBackgroundImageUrls, getImageStack, getVendorImageUrl } from '@/utils/deviceImageUrls';

function device(type: string, height: number, vendor = ''): Device {
  return { name: 'dev', type, height, vendor, position: 1, orientation: 'front', powerState: 'ON' };
}

const IMAGE_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'assets', 'img');

function fileName(url: string): string {
  return url.split('/').pop() ?? '';
}

describe('deviceImageUrls', () => {
  it('maps vendor strings to their chassis artwork', () => {
    expect(fileName(getVendorImageUrl(device('node', 1, 'Dell Inc.'), 1))).toBe('dell-1u.png');
    expect(fileName(getVendorImageUrl(device('node', 2, 'HPE'), 2))).toBe('hpe-2u.png');
    expect(fileName(getVendorImageUrl(device('node', 2, 'HP'), 2))).toBe('hpe-2u.png');
    expect(fileName(getVendorImageUrl(device('node', 3, 'FUJITSU'), 3))).toBe('fujitsu-3u.png');
    expect(fileName(getVendorImageUrl(device('node', 4, 'Bull SAS'), 4))).toBe('bull-4u.png');
    expect(fileName(getVendorImageUrl(device('node', 5, 'NEC'), 5))).toBe('nec-5u.png');
    expect(fileName(getVendorImageUrl(device('node', 5, 'NEC Corporation'), 5))).toBe('nec-5u.png');
    expect(fileName(getVendorImageUrl(device('node', 5, 'Connect Tech'), 5))).toBe('default-5u.png');
    expect(fileName(getVendorImageUrl(device('node', 6, 'Unknown'), 6))).toBe('default-6u.png');
    expect(fileName(getVendorImageUrl(device('controller', 7, ''), 7))).toBe('default-7u.png');
  });

  it('draws 5U to 7U chassis with one image and keeps stacking other devices', () => {
    expect(getImageStack(device('node', 7, 'Lenovo'))).toEqual([7]);
    expect(getImageStack(device('node', 10, 'Lenovo'))).toEqual([8, 2]);
    expect(getImageStack(device('otherdevices', 7))).toEqual([4, 3]);
  });

  it('only asks for images that exist', () => {
    const vendors = ['', 'Supermicro', 'Dell', 'HPE', 'Lenovo', 'Fujitsu', 'Bull', 'NEC'];
    const devices = [
      ...vendors.flatMap((vendor) => [1, 2, 3, 4, 5, 6, 7, 8, 9].map((h) => device('node', h, vendor))),
      ...[0, 1, 2, 3, 4, 5, 6, 7, 8].map((h) => device('otherdevices', h)),
      device('switch', 2),
    ];
    for (const d of devices) {
      for (const url of getDeviceBackgroundImageUrls(d)) {
        expect(existsSync(join(IMAGE_DIR, fileName(url))), `${d.type} ${d.vendor} ${d.height}U -> ${url}`).toBe(true);
      }
    }
  });
});
