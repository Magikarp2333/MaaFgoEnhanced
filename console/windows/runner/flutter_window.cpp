#include "flutter_window.h"

#include <optional>
#include <shellapi.h>
#include <flutter/method_channel.h>
#include <flutter/standard_method_codec.h>

#include "utils.h"

#include "flutter/generated_plugin_registrant.h"

FlutterWindow::FlutterWindow(const flutter::DartProject& project)
    : project_(project) {}

FlutterWindow::~FlutterWindow() {}

bool FlutterWindow::OnCreate() {
  if (!Win32Window::OnCreate()) {
    return false;
  }

  RECT frame = GetClientArea();

  // The size here must match the window dimensions to avoid unnecessary surface
  // creation / destruction in the startup path.
  flutter_controller_ = std::make_unique<flutter::FlutterViewController>(
      frame.right - frame.left, frame.bottom - frame.top, project_);
  // Ensure that basic setup of the controller was successful.
  if (!flutter_controller_->engine() || !flutter_controller_->view()) {
    return false;
  }
  RegisterPlugins(flutter_controller_->engine());
  SetChildContent(flutter_controller_->view()->GetNativeWindow());

  // The shell only accepts files while the BOX import dialog is active.
  auto drops = flutter::MethodChannel<flutter::EncodableValue>(
      flutter_controller_->engine()->messenger(), "maafgo/box-drop",
      &flutter::StandardMethodCodec::GetInstance());
  drops.SetMethodCallHandler([this](const auto& call, auto result) {
    if (call.method_name() != "listen" && call.method_name() != "stop") {
      result->NotImplemented();
      return;
    }
    DragAcceptFiles(GetHandle(), call.method_name() == "listen");
    result->Success();
  });

  flutter_controller_->engine()->SetNextFrameCallback([&]() {
    this->Show();
  });

  // Flutter can complete the first frame before the "show window" callback is
  // registered. The following call ensures a frame is pending to ensure the
  // window is shown. It is a no-op if the first frame hasn't completed yet.
  flutter_controller_->ForceRedraw();

  return true;
}

void FlutterWindow::OnDestroy() {
  if (flutter_controller_) {
    flutter_controller_ = nullptr;
  }

  Win32Window::OnDestroy();
}

LRESULT
FlutterWindow::MessageHandler(HWND hwnd, UINT const message,
                              WPARAM const wparam,
                              LPARAM const lparam) noexcept {
  // Give Flutter, including plugins, an opportunity to handle window messages.
  if (flutter_controller_) {
    std::optional<LRESULT> result =
        flutter_controller_->HandleTopLevelWindowProc(hwnd, message, wparam,
                                                      lparam);
    if (result) {
      return *result;
    }
  }

  switch (message) {
    case WM_DROPFILES: {
      HDROP drop = reinterpret_cast<HDROP>(wparam);
      std::string path;
      if (DragQueryFileW(drop, 0xFFFFFFFF, nullptr, 0) == 1) {
        UINT length = DragQueryFileW(drop, 0, nullptr, 0);
        if (length > 0 && length < 32768) {
          std::wstring buffer(length + 1, L'\0');
          if (DragQueryFileW(drop, 0, buffer.data(), length + 1) == length) {
            path = Utf8FromUtf16(buffer.c_str());
          }
        }
      }
      DragFinish(drop);
      if (flutter_controller_) {
        flutter::MethodChannel<flutter::EncodableValue>(
            flutter_controller_->engine()->messenger(), "maafgo/box-drop",
            &flutter::StandardMethodCodec::GetInstance())
            .InvokeMethod("file", std::make_unique<flutter::EncodableValue>(path));
      }
      return 0;
    }
    case WM_FONTCHANGE:
      flutter_controller_->engine()->ReloadSystemFonts();
      break;
  }

  return Win32Window::MessageHandler(hwnd, message, wparam, lparam);
}
