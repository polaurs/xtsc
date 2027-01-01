/* Test-only access to the same device and back buffer. This translation unit
   replaces the example bridge when --feature readback is selected. */
#include "../../examples/d3d11/bridge.c"

static bool adapter_info(Renderer *r) {
  IDXGIDevice *device = NULL;
  IDXGIAdapter *adapter = NULL;
  IDXGIAdapter1 *info = NULL;
  DXGI_ADAPTER_DESC1 desc;
  char name[512];
  bool ok = checked("DXGI device", ID3D11Device_QueryInterface(r->device, &IID_IDXGIDevice,
                                                               (void **)&device))
    && checked("adapter", IDXGIDevice_GetAdapter(device, &adapter))
    && checked("adapter info", IDXGIAdapter_QueryInterface(adapter, &IID_IDXGIAdapter1, (void **)&info))
    && checked("adapter description", IDXGIAdapter1_GetDesc1(info, &desc))
    && WideCharToMultiByte(CP_UTF8, 0, desc.Description, -1, name, sizeof(name), NULL, NULL) > 0;
  if (ok) {
    printf("adapter %s %04x:%04x %s\n",
           desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE ? "software" : "hardware",
           desc.VendorId, desc.DeviceId, name);
    fflush(stdout);
  }
  if (info) IDXGIAdapter1_Release(info);
  if (adapter) IDXGIAdapter_Release(adapter);
  if (device) IDXGIDevice_Release(device);
  return ok;
}

bool probe_frame(uint32_t index) {
  Renderer *r = &renderer;
  RECT client;
  if (!r->target || index > 5 || !GetClientRect(r->window, &client)
      || (UINT)client.right != r->width || (UINT)client.bottom != r->height) return false;
  if (!index && !adapter_info(r)) return false;
  ID3D11Texture2D *back = NULL, *staging = NULL;
  bool ok = false;
  if (!checked("readback source", IDXGISwapChain_GetBuffer(r->chain, 0,
                                     &IID_ID3D11Texture2D, (void **)&back))) return false;
  D3D11_TEXTURE2D_DESC desc;
  ID3D11Texture2D_GetDesc(back, &desc);
  if (desc.Format != DXGI_FORMAT_R8G8B8A8_UNORM || desc.Width != r->width ||
      desc.Height != r->height || desc.SampleDesc.Count != 1) goto done;
  desc.Usage = D3D11_USAGE_STAGING;
  desc.BindFlags = desc.MiscFlags = 0;
  desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
  if (!checked("readback texture", ID3D11Device_CreateTexture2D(r->device, &desc, NULL, &staging))) goto done;
  ID3D11DeviceContext_CopyResource(r->context, (ID3D11Resource *)staging, (ID3D11Resource *)back);
  D3D11_MAPPED_SUBRESOURCE map;
  if (!checked("readback map", ID3D11DeviceContext_Map(r->context, (ID3D11Resource *)staging,
                                                        0, D3D11_MAP_READ, 0, &map))) goto done;
  char path[] = "frame0.rgba";
  path[5] = (char)('0' + index);
  FILE *f = fopen(path, "wb");
  if (f) {
    uint32_t size[] = {desc.Width, desc.Height};
    ok = map.RowPitch >= 4 * desc.Width && fwrite(size, sizeof(size), 1, f) == 1;
    for (UINT y = 0; y < desc.Height && ok; ++y) {
      const uint8_t *row = (uint8_t *)map.pData + (size_t)y * map.RowPitch;
      ok = fwrite(row, 4, desc.Width, f) == desc.Width;
    }
    if (fclose(f) != 0) ok = false;
  }
  ID3D11DeviceContext_Unmap(r->context, (ID3D11Resource *)staging, 0);
done:
  if (staging) ID3D11Texture2D_Release(staging);
  ID3D11Texture2D_Release(back);
  return ok;
}

bool probe_minimize(bool minimized, bool visible) {
  HWND window = renderer.window;
  if (!window || (IsWindowVisible(window) != 0) != visible) return false;
  if (visible) {
    ShowWindow(window, minimized ? SW_SHOWMINNOACTIVE : SW_SHOWNOACTIVATE);
    return (IsIconic(window) != 0) == minimized;
  }
  /* Do not make an unattended test window visible. Exercise WM_SIZE with the
     real client dimensions on restore, separately from actual iconification. */
  RECT rect;
  return GetClientRect(window, &rect) &&
    PostMessageW(window, WM_SIZE, minimized ? SIZE_MINIMIZED : SIZE_RESTORED,
                 minimized ? 0 : MAKELPARAM(rect.right, rect.bottom)) != 0;
}

/* Drive the real interactive loop, without sending input to other windows.
   The bounded sequence fails if Escape does not close on the following poll. */
bool probe_controls(uint32_t index) {
  static uint32_t next;
  uint32_t frame = next++;
  if (index != 1 || frame >= 6 || !probe_frame(frame)) return false;
  if (frame == 0 || frame == 4) Sleep(50);
  if (frame != 1 && frame != 3 && frame != 5) return true;
  WPARAM key = frame == 5 ? VK_ESCAPE : VK_SPACE;
  return PostMessageW(renderer.window, WM_KEYDOWN, key, 1)
      && PostMessageW(renderer.window, WM_KEYUP, key, 0xc0000001);
}
