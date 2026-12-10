#include <node_api.h>
#import <AppKit/AppKit.h>
#import <Foundation/Foundation.h>
#import <objc/message.h>
#import <objc/runtime.h>
#include <math.h>
#include <string.h>

namespace {

static const void *kOrigFrameAssocKey = &kOrigFrameAssocKey;

static bool gInstalled = false;
static double gEdgeHeight = 3.0;
static bool gRevealed = false;
static bool gApplyingInternalFrame = false;
static NSRect gLastClampedFrame = NSZeroRect;
static NSRect gLastOriginalFrame = NSZeroRect;

static Class gDetectionWindowClass = Nil;
static Class gCompanionControllerClass = Nil;
static Ivar gIvarMouseDetectionWindow = nullptr;
static Ivar gIvarToolbarWindow = nullptr;
static Ivar gIvarToolbarReveal = nullptr;
static Ivar gIvarMenuBarReveal = nullptr;
static Ivar gIvarMenuTrackingCount = nullptr;

using SetFrameDisplayIMP = void (*)(id, SEL, NSRect, BOOL);
using MouseEventIMP = void (*)(id, SEL, id);
using SetRevealIMP = void (*)(id, SEL, double);
using UpdateRevealPairIMP = void (*)(id, SEL, double, double);
using VoidIMP = void (*)(id, SEL);

static SetFrameDisplayIMP gOrigSetFrameDisplay = nullptr;
static MouseEventIMP gOrigMouseEntered = nullptr;
static MouseEventIMP gOrigMouseExited = nullptr;
static SetRevealIMP gOrigSetToolbarReveal = nullptr;
static SetRevealIMP gOrigSetMenuBarReveal = nullptr;
static UpdateRevealPairIMP gOrigUpdateMenuBarAndToolbarReveal = nullptr;
static MouseEventIMP gOrigAnimationDidEnd = nullptr;
static MouseEventIMP gOrigAnimationDidStop = nullptr;
static MouseEventIMP gOrigMenuEndedTracking = nullptr;
static MouseEventIMP gOrigWindowWillExitFullScreen = nullptr;
static VoidIMP gOrigUpdateDetectionWindow = nullptr;

static double ClampEdgeHeight(double raw) {
  if (!isfinite(raw)) return 3.0;
  if (raw < 1.0) return 1.0;
  if (raw > 12.0) return 12.0;
  return raw;
}

static bool IsFullScreenHelperWindow(NSWindow *win) {
  if (!win) return true;
  if (gDetectionWindowClass && [win isKindOfClass:gDetectionWindowClass]) return true;
  NSString *clsName = NSStringFromClass([win class]);
  if ([clsName containsString:@"FullScreen"] || [clsName containsString:@"StatusBar"]) {
    return true;
  }
  return false;
}

static double ReadDoubleIvar(id obj, Ivar ivar) {
  if (!obj || !ivar) return 0.0;
  ptrdiff_t offset = ivar_getOffset(ivar);
  const char *raw = reinterpret_cast<const char *>((__bridge void *)obj);
  double val = 0.0;
  memcpy(&val, raw + offset, sizeof(double));
  return isfinite(val) ? val : 0.0;
}

static int64_t ReadInt64Ivar(id obj, Ivar ivar) {
  if (!obj || !ivar) return 0;
  ptrdiff_t offset = ivar_getOffset(ivar);
  const char *raw = reinterpret_cast<const char *>((__bridge void *)obj);
  int64_t val = 0;
  memcpy(&val, raw + offset, sizeof(int64_t));
  return val;
}

static id ReadObjectIvar(id obj, Ivar ivar) {
  if (!obj || !ivar) return nil;
  return object_getIvar(obj, ivar);
}

static NSScreen *FindScreenForRect(NSRect rect) {
  CGFloat midX = NSMidX(rect);
  CGFloat maxY = NSMaxY(rect);
  NSScreen *best = nil;
  CGFloat bestDist = 1e9;
  for (NSScreen *scr in [NSScreen screens]) {
    NSRect sf = scr.frame;
    if (midX >= NSMinX(sf) - 2.0 && midX <= NSMaxX(sf) + 2.0) {
      CGFloat dist = fabs(NSMaxY(sf) - maxY);
      if (dist < bestDist) {
        bestDist = dist;
        best = scr;
      }
    }
  }
  return best;
}

static NSWindow *FindFullScreenContentWindowOnScreen(NSScreen *targetScreen, NSRect detFrame) {
  NSRect targetRect = targetScreen ? targetScreen.frame : detFrame;
  CGFloat midX = NSMidX(detFrame);
  NSWindow *best = nil;
  CGFloat bestArea = 0.0;
  for (NSWindow *win in [NSApp windows]) {
    if (IsFullScreenHelperWindow(win)) continue;
    if ((win.styleMask & NSWindowStyleMaskFullScreen) == 0) continue;
    NSRect wf = win.frame;
    if (wf.size.width < 200.0 || wf.size.height < 200.0) continue;
    if (midX < NSMinX(wf) - 2.0 || midX > NSMaxX(wf) + 2.0) continue;
    if (targetScreen && fabs(NSMinX(wf) - NSMinX(targetRect)) > 40.0 &&
        !NSIntersectsRect(wf, targetRect)) {
      continue;
    }
    CGFloat area = wf.size.width * wf.size.height;
    if (area > bestArea) {
      bestArea = area;
      best = win;
    }
  }
  return best;
}

static double ComputeTopGapForDetection(NSRect fullFrame) {
  NSScreen *scr = FindScreenForRect(fullFrame);
  if (!scr) return 0.0;
  NSWindow *contentWin = FindFullScreenContentWindowOnScreen(scr, fullFrame);
  if (!contentWin) {
    if (@available(macOS 12.0, *)) {
      double safeTop = scr.safeAreaInsets.top;
      if (isfinite(safeTop) && safeTop > 0.0 && safeTop <= 64.0) {
        return safeTop;
      }
    }
    return 0.0;
  }
  double gap = NSMaxY(scr.frame) - NSMaxY(contentWin.frame);
  if (!isfinite(gap) || gap < 0.0) return 0.0;
  // On notch displays where fullscreen content starts below the notch (e.g. 29..44pt),
  // keep the detection zone inside the notch area so hovering the notch still works
  // while never overlapping the app header below it.
  if (gap > 64.0) return 0.0;
  return gap;
}

static NSRect ComputeClampedFrame(NSRect fullFrame) {
  if (fullFrame.size.height <= 0.0 || fullFrame.size.width <= 0.0) return fullFrame;
  double topGap = ComputeTopGapForDetection(fullFrame);
  double targetH = fmax(gEdgeHeight, topGap);
  if (targetH >= fullFrame.size.height) return fullFrame;
  CGFloat topY = NSMaxY(fullFrame);
  return NSMakeRect(fullFrame.origin.x, topY - targetH, fullFrame.size.width, targetH);
}

static NSRect GetStoredOriginalFrame(NSWindow *detWin) {
  if (!detWin) return NSZeroRect;
  NSValue *val = objc_getAssociatedObject(detWin, kOrigFrameAssocKey);
  if (val) {
    NSRect r = [val rectValue];
    if (r.size.width > 0.0 && r.size.height > 0.0) return r;
  }
  return detWin.frame;
}

static void StoreOriginalFrameIfFull(NSWindow *detWin, NSRect frame) {
  if (!detWin) return;
  if (frame.size.width <= 0.0 || frame.size.height <= 0.0) return;
  NSValue *existing = objc_getAssociatedObject(detWin, kOrigFrameAssocKey);
  if (!existing || frame.size.height > gEdgeHeight + 2.0) {
    objc_setAssociatedObject(detWin, kOrigFrameAssocKey, [NSValue valueWithRect:frame],
                             OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    gLastOriginalFrame = frame;
  }
}

static void SyncDetectionTrackingAreas(NSWindow *detWin) {
  if (!detWin) return;
  NSView *cv = detWin.contentView;
  if (!cv) return;
  NSRect bounds = cv.bounds;
  BOOL mouseInside = NSPointInRect([NSEvent mouseLocation], detWin.frame);
  NSArray<NSTrackingArea *> *areas = [[cv trackingAreas] copy];
  for (NSTrackingArea *area in areas) {
    NSTrackingAreaOptions opts = area.options;
    if ((opts & NSTrackingInVisibleRect) != 0) continue;
    if (!NSEqualRects(area.rect, bounds)) {
      NSTrackingAreaOptions nextOpts = opts & ~NSTrackingAssumeInside;
      if (mouseInside) nextOpts |= NSTrackingAssumeInside;
      NSTrackingArea *replacement = [[NSTrackingArea alloc] initWithRect:bounds
                                                                 options:nextOpts
                                                                   owner:area.owner
                                                                userInfo:area.userInfo];
      [cv removeTrackingArea:area];
      [cv addTrackingArea:replacement];
    }
  }
}

static void ApplyFrameDirect(NSWindow *detWin, NSRect targetFrame) {
  if (!detWin || !gOrigSetFrameDisplay) return;
  if (NSEqualRects(detWin.frame, targetFrame)) {
    SyncDetectionTrackingAreas(detWin);
    return;
  }
  gApplyingInternalFrame = true;
  gOrigSetFrameDisplay(detWin, @selector(setFrame:display:), targetFrame, YES);
  gApplyingInternalFrame = false;
  SyncDetectionTrackingAreas(detWin);
}

static bool IsControllerRevealed(id controller) {
  if (!controller) return false;
  if (ReadInt64Ivar(controller, gIvarMenuTrackingCount) > 0) return true;
  double tbReveal = ReadDoubleIvar(controller, gIvarToolbarReveal);
  double mbReveal = ReadDoubleIvar(controller, gIvarMenuBarReveal);
  if (tbReveal > 0.05 || mbReveal > 0.05) return true;
  id tbWinObj = ReadObjectIvar(controller, gIvarToolbarWindow);
  if ([tbWinObj isKindOfClass:[NSWindow class]]) {
    NSWindow *tbWin = (NSWindow *)tbWinObj;
    if (tbWin.isVisible && tbWin.alphaValue > 0.05) return true;
  }
  return false;
}

static bool IsAnyToolbarWindowVisible() {
  for (NSWindow *win in [NSApp windows]) {
    NSString *clsName = NSStringFromClass([win class]);
    if ([clsName isEqualToString:@"NSToolbarFullScreenWindow"]) {
      if (win.isVisible && win.alphaValue > 0.05) return true;
    }
  }
  return false;
}

static void ClampDetectionWindowIfHidden(NSWindow *detWin, id controller) {
  if (!detWin) return;
  bool revealed = controller ? IsControllerRevealed(controller) : IsAnyToolbarWindowVisible();
  if (revealed) {
    gRevealed = true;
    NSRect fullFrame = GetStoredOriginalFrame(detWin);
    if (fullFrame.size.height > detWin.frame.size.height + 0.5) {
      ApplyFrameDirect(detWin, fullFrame);
    }
    return;
  }
  gRevealed = false;
  NSRect fullFrame = GetStoredOriginalFrame(detWin);
  NSRect clamped = ComputeClampedFrame(fullFrame);
  gLastClampedFrame = clamped;
  ApplyFrameDirect(detWin, clamped);
}

static void ExpandDetectionWindowForReveal(NSWindow *detWin) {
  if (!detWin) return;
  gRevealed = true;
  NSRect fullFrame = GetStoredOriginalFrame(detWin);
  // Ensure expanded detection frame covers at least the 34pt revealed titlebar
  // so moving down to click the traffic lights does not prematurely close it,
  // and never shrink an already-expanded menu-bar + toolbar detection frame.
  double minRevealH = fmax(fullFrame.size.height, 34.0);
  if (detWin.frame.size.height >= minRevealH - 0.5 && detWin.frame.size.width > 0.0) {
    SyncDetectionTrackingAreas(detWin);
    return;
  }
  if (fullFrame.size.height < 34.0 && fullFrame.size.width > 0.0) {
    CGFloat topY = NSMaxY(fullFrame);
    fullFrame = NSMakeRect(fullFrame.origin.x, topY - 34.0, fullFrame.size.width, 34.0);
  }
  ApplyFrameDirect(detWin, fullFrame);
}

static int RefreshAllDetectionWindows() {
  if (!gDetectionWindowClass) return 0;
  int count = 0;
  bool anyVisible = IsAnyToolbarWindowVisible();
  if (!anyVisible) gRevealed = false;
  for (NSWindow *win in [NSApp windows]) {
    if ([win isKindOfClass:gDetectionWindowClass]) {
      StoreOriginalFrameIfFull(win, win.frame);
      ClampDetectionWindowIfHidden(win, nil);
      count += 1;
    }
  }
  return count;
}

static void SwizzledSetFrameDisplay(id self, SEL _cmd, NSRect frame, BOOL flag) {
  if (!gOrigSetFrameDisplay) return;
  NSWindow *detWin = (NSWindow *)self;
  if (gApplyingInternalFrame) {
    gOrigSetFrameDisplay(self, _cmd, frame, flag);
    return;
  }
  StoreOriginalFrameIfFull(detWin, frame);
  if (gRevealed || IsAnyToolbarWindowVisible()) {
    gOrigSetFrameDisplay(self, _cmd, frame, flag);
    SyncDetectionTrackingAreas(detWin);
    return;
  }
  NSRect clamped = ComputeClampedFrame(frame);
  gLastClampedFrame = clamped;
  gOrigSetFrameDisplay(self, _cmd, clamped, flag);
  SyncDetectionTrackingAreas(detWin);
}

static void SwizzledMouseEntered(id self, SEL _cmd, id event) {
  if (!gOrigMouseEntered) return;
  NSWindow *detWin = nil;
  id detObj = ReadObjectIvar(self, gIvarMouseDetectionWindow);
  if ([detObj isKindOfClass:[NSWindow class]]) {
    detWin = (NSWindow *)detObj;
  }
  bool shouldExpandAfter = false;
  if (detWin && !IsControllerRevealed(self)) {
    NSRect fullFrame = GetStoredOriginalFrame(detWin);
    double topGap = ComputeTopGapForDetection(fullFrame);
    double allowedDepth = fmax(gEdgeHeight, topGap) + 1.5;
    NSPoint mouseLoc = [NSEvent mouseLocation];
    double distFromTop = NSMaxY(fullFrame) - mouseLoc.y;
    if (isfinite(distFromTop) && distFromTop > allowedDepth) {
      // Stray mouseEntered outside the top-edge strip: re-clamp and ignore.
      ClampDetectionWindowIfHidden(detWin, self);
      return;
    }
    gRevealed = true;
    shouldExpandAfter = true;
  }
  gOrigMouseEntered(self, _cmd, event);
  if (shouldExpandAfter && detWin) {
    ExpandDetectionWindowForReveal(detWin);
  }
}

static void SwizzledUpdateDetectionWindow(id self, SEL _cmd) {
  if (gOrigUpdateDetectionWindow) {
    gOrigUpdateDetectionWindow(self, _cmd);
  }
  id detObj = ReadObjectIvar(self, gIvarMouseDetectionWindow);
  if ([detObj isKindOfClass:[NSWindow class]]) {
    NSWindow *detWin = (NSWindow *)detObj;
    StoreOriginalFrameIfFull(detWin, detWin.frame);
    ClampDetectionWindowIfHidden(detWin, self);
  }
}

static void ScheduleReclampCheck(id controller, int delayMs) {
  if (!controller) return;
  __weak id weakCtrl = controller;
  dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(delayMs * NSEC_PER_MSEC)),
                 dispatch_get_main_queue(), ^{
                   id strongCtrl = weakCtrl;
                   if (!strongCtrl) return;
                   id detObj = ReadObjectIvar(strongCtrl, gIvarMouseDetectionWindow);
                   if ([detObj isKindOfClass:[NSWindow class]]) {
                     ClampDetectionWindowIfHidden((NSWindow *)detObj, strongCtrl);
                   }
                 });
}

static void SwizzledMouseExited(id self, SEL _cmd, id event) {
  if (gOrigMouseExited) {
    gOrigMouseExited(self, _cmd, event);
  }
  ScheduleReclampCheck(self, 80);
  ScheduleReclampCheck(self, 360);
  ScheduleReclampCheck(self, 720);
}

static void HandleRevealStateChanged(id controller) {
  id detObj = ReadObjectIvar(controller, gIvarMouseDetectionWindow);
  if (![detObj isKindOfClass:[NSWindow class]]) return;
  NSWindow *detWin = (NSWindow *)detObj;
  if (IsControllerRevealed(controller)) {
    ExpandDetectionWindowForReveal(detWin);
  } else {
    NSRect fullFrame = GetStoredOriginalFrame(detWin);
    double topGap = ComputeTopGapForDetection(fullFrame);
    double allowedDepth = fmax(gEdgeHeight, topGap) + 1.5;
    NSPoint mouseLoc = [NSEvent mouseLocation];
    double distFromTop = NSMaxY(fullFrame) - mouseLoc.y;
    if (!isfinite(distFromTop) || distFromTop > allowedDepth) {
      ClampDetectionWindowIfHidden(detWin, controller);
    }
  }
}

static void SwizzledSetToolbarReveal(id self, SEL _cmd, double val) {
  if (gOrigSetToolbarReveal) {
    gOrigSetToolbarReveal(self, _cmd, val);
  }
  HandleRevealStateChanged(self);
}

static void SwizzledSetMenuBarReveal(id self, SEL _cmd, double val) {
  if (gOrigSetMenuBarReveal) {
    gOrigSetMenuBarReveal(self, _cmd, val);
  }
  HandleRevealStateChanged(self);
}

static void SwizzledUpdateMenuBarAndToolbarReveal(id self, SEL _cmd, double mbVal, double tbVal) {
  if (gOrigUpdateMenuBarAndToolbarReveal) {
    gOrigUpdateMenuBarAndToolbarReveal(self, _cmd, mbVal, tbVal);
  }
  HandleRevealStateChanged(self);
}

static void SwizzledAnimationDidEnd(id self, SEL _cmd, id anim) {
  if (gOrigAnimationDidEnd) {
    gOrigAnimationDidEnd(self, _cmd, anim);
  }
  HandleRevealStateChanged(self);
  ScheduleReclampCheck(self, 60);
}

static void SwizzledAnimationDidStop(id self, SEL _cmd, id anim) {
  if (gOrigAnimationDidStop) {
    gOrigAnimationDidStop(self, _cmd, anim);
  }
  HandleRevealStateChanged(self);
  ScheduleReclampCheck(self, 60);
}

static void SwizzledMenuEndedTracking(id self, SEL _cmd, id note) {
  if (gOrigMenuEndedTracking) {
    gOrigMenuEndedTracking(self, _cmd, note);
  }
  ScheduleReclampCheck(self, 120);
  ScheduleReclampCheck(self, 400);
}

static void SwizzledWindowWillExitFullScreen(id self, SEL _cmd, id note) {
  gRevealed = false;
  if (gOrigWindowWillExitFullScreen) {
    gOrigWindowWillExitFullScreen(self, _cmd, note);
  }
}

static double ReadEdgeHeightOption(napi_env env, size_t argc, napi_value *argv, double fallback) {
  if (argc < 1) return fallback;
  napi_valuetype t = napi_undefined;
  if (napi_typeof(env, argv[0], &t) != napi_ok) return fallback;
  if (t == napi_number) {
    double v = fallback;
    if (napi_get_value_double(env, argv[0], &v) == napi_ok) return ClampEdgeHeight(v);
  } else if (t == napi_object) {
    bool hasProp = false;
    if (napi_has_named_property(env, argv[0], "edgeHeight", &hasProp) == napi_ok && hasProp) {
      napi_value prop;
      if (napi_get_named_property(env, argv[0], "edgeHeight", &prop) == napi_ok) {
        double v = fallback;
        if (napi_get_value_double(env, prop, &v) == napi_ok) return ClampEdgeHeight(v);
      }
    }
  }
  return fallback;
}

static void SetBoolProp(napi_env env, napi_value obj, const char *key, bool val) {
  napi_value v;
  napi_get_boolean(env, val, &v);
  napi_set_named_property(env, obj, key, v);
}

static void SetNumberProp(napi_env env, napi_value obj, const char *key, double val) {
  napi_value v;
  napi_create_double(env, val, &v);
  napi_set_named_property(env, obj, key, v);
}

static void SetStringProp(napi_env env, napi_value obj, const char *key, const char *val) {
  napi_value v;
  napi_create_string_utf8(env, val ? val : "", NAPI_AUTO_LENGTH, &v);
  napi_set_named_property(env, obj, key, v);
}

static napi_value CreateRectObject(napi_env env, NSRect r) {
  napi_value obj;
  napi_create_object(env, &obj);
  SetNumberProp(env, obj, "x", r.origin.x);
  SetNumberProp(env, obj, "y", r.origin.y);
  SetNumberProp(env, obj, "width", r.size.width);
  SetNumberProp(env, obj, "height", r.size.height);
  return obj;
}

static napi_value InstallHook(napi_env env, napi_callback_info info) {
  size_t argc = 1;
  napi_value argv[1];
  napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
  gEdgeHeight = ReadEdgeHeightOption(env, argc, argv, gEdgeHeight);

  napi_value res;
  napi_create_object(env, &res);

  if (gInstalled) {
    int refreshed = RefreshAllDetectionWindows();
    SetBoolProp(env, res, "ok", true);
    SetBoolProp(env, res, "installed", true);
    SetNumberProp(env, res, "edgeHeight", gEdgeHeight);
    SetNumberProp(env, res, "clampedCount", refreshed);
    SetStringProp(env, res, "reason", "already_installed");
    return res;
  }

  gDetectionWindowClass = objc_getClass("_NSFullScreenMouseDetectionWindow");
  gCompanionControllerClass = objc_getClass("_NSFullScreenMenuBarCompanionController");

  if (!gDetectionWindowClass || !gCompanionControllerClass) {
    SetBoolProp(env, res, "ok", true);
    SetBoolProp(env, res, "installed", false);
    SetNumberProp(env, res, "edgeHeight", gEdgeHeight);
    SetStringProp(env, res, "reason", "appkit_class_missing");
    return res;
  }

  Method mSetFrame = class_getInstanceMethod(gDetectionWindowClass, @selector(setFrame:display:));
  Method mEntered = class_getInstanceMethod(gCompanionControllerClass, @selector(mouseEntered:));
  Method mExited = class_getInstanceMethod(gCompanionControllerClass, @selector(mouseExited:));
  Method mSetTbRev = class_getInstanceMethod(gCompanionControllerClass, sel_registerName("setToolbarWindowReveal:"));
  Method mSetMbRev = class_getInstanceMethod(gCompanionControllerClass, sel_registerName("setMenuBarReveal:"));
  Method mUpdateRevPair = class_getInstanceMethod(gCompanionControllerClass, sel_registerName("_updateMenuBarReveal:toolbarReveal:"));
  Method mAnimEnd = class_getInstanceMethod(gCompanionControllerClass, sel_registerName("animationDidEnd:"));
  Method mAnimStop = class_getInstanceMethod(gCompanionControllerClass, sel_registerName("animationDidStop:"));
  Method mMenuEnd = class_getInstanceMethod(gCompanionControllerClass, sel_registerName("someMenuEndedTracking:"));
  Method mWillExitFs = class_getInstanceMethod(gCompanionControllerClass, sel_registerName("windowWillExitFullScreenNotification:"));
  Method mUpdateDet = class_getInstanceMethod(gCompanionControllerClass, sel_registerName("_updateMouseDetectionWindowIfNecessary"));

  if (!mSetFrame || !mEntered) {
    SetBoolProp(env, res, "ok", true);
    SetBoolProp(env, res, "installed", false);
    SetNumberProp(env, res, "edgeHeight", gEdgeHeight);
    SetStringProp(env, res, "reason", "appkit_selector_missing");
    return res;
  }

  gIvarMouseDetectionWindow = class_getInstanceVariable(gCompanionControllerClass, "_mouseDetectionWindow");
  gIvarToolbarWindow = class_getInstanceVariable(gCompanionControllerClass, "_toolbarWindow");
  gIvarToolbarReveal = class_getInstanceVariable(gCompanionControllerClass, "_toolbarWindowReveal");
  gIvarMenuBarReveal = class_getInstanceVariable(gCompanionControllerClass, "_menuBarReveal");
  gIvarMenuTrackingCount = class_getInstanceVariable(gCompanionControllerClass, "_menuTrackingCount");

  gOrigSetFrameDisplay = reinterpret_cast<SetFrameDisplayIMP>(
      method_setImplementation(mSetFrame, reinterpret_cast<IMP>(SwizzledSetFrameDisplay)));
  gOrigMouseEntered = reinterpret_cast<MouseEventIMP>(
      method_setImplementation(mEntered, reinterpret_cast<IMP>(SwizzledMouseEntered)));
  if (mExited) {
    gOrigMouseExited = reinterpret_cast<MouseEventIMP>(
        method_setImplementation(mExited, reinterpret_cast<IMP>(SwizzledMouseExited)));
  }
  if (mSetTbRev) {
    gOrigSetToolbarReveal = reinterpret_cast<SetRevealIMP>(
        method_setImplementation(mSetTbRev, reinterpret_cast<IMP>(SwizzledSetToolbarReveal)));
  }
  if (mSetMbRev) {
    gOrigSetMenuBarReveal = reinterpret_cast<SetRevealIMP>(
        method_setImplementation(mSetMbRev, reinterpret_cast<IMP>(SwizzledSetMenuBarReveal)));
  }
  if (mUpdateRevPair) {
    gOrigUpdateMenuBarAndToolbarReveal = reinterpret_cast<UpdateRevealPairIMP>(
        method_setImplementation(mUpdateRevPair, reinterpret_cast<IMP>(SwizzledUpdateMenuBarAndToolbarReveal)));
  }
  if (mAnimEnd) {
    gOrigAnimationDidEnd = reinterpret_cast<MouseEventIMP>(
        method_setImplementation(mAnimEnd, reinterpret_cast<IMP>(SwizzledAnimationDidEnd)));
  }
  if (mAnimStop) {
    gOrigAnimationDidStop = reinterpret_cast<MouseEventIMP>(
        method_setImplementation(mAnimStop, reinterpret_cast<IMP>(SwizzledAnimationDidStop)));
  }
  if (mMenuEnd) {
    gOrigMenuEndedTracking = reinterpret_cast<MouseEventIMP>(
        method_setImplementation(mMenuEnd, reinterpret_cast<IMP>(SwizzledMenuEndedTracking)));
  }
  if (mWillExitFs) {
    gOrigWindowWillExitFullScreen = reinterpret_cast<MouseEventIMP>(
        method_setImplementation(mWillExitFs, reinterpret_cast<IMP>(SwizzledWindowWillExitFullScreen)));
  }
  if (mUpdateDet) {
    gOrigUpdateDetectionWindow = reinterpret_cast<VoidIMP>(
        method_setImplementation(mUpdateDet, reinterpret_cast<IMP>(SwizzledUpdateDetectionWindow)));
  }

  gInstalled = true;
  int refreshed = RefreshAllDetectionWindows();

  SetBoolProp(env, res, "ok", true);
  SetBoolProp(env, res, "installed", true);
  SetNumberProp(env, res, "edgeHeight", gEdgeHeight);
  SetNumberProp(env, res, "clampedCount", refreshed);
  SetStringProp(env, res, "reason", "installed");
  return res;
}

static napi_value RefreshHook(napi_env env, napi_callback_info info) {
  size_t argc = 1;
  napi_value argv[1];
  napi_get_cb_info(env, info, &argc, argv, nullptr, nullptr);
  gEdgeHeight = ReadEdgeHeightOption(env, argc, argv, gEdgeHeight);

  int count = gInstalled ? RefreshAllDetectionWindows() : 0;
  napi_value res;
  napi_create_object(env, &res);
  SetBoolProp(env, res, "ok", true);
  SetBoolProp(env, res, "installed", gInstalled);
  SetNumberProp(env, res, "edgeHeight", gEdgeHeight);
  SetNumberProp(env, res, "clampedCount", count);
  return res;
}

static napi_value GetState(napi_env env, napi_callback_info /*info*/) {
  napi_value res;
  napi_create_object(env, &res);
  SetBoolProp(env, res, "installed", gInstalled);
  SetBoolProp(env, res, "revealed", gRevealed);
  SetNumberProp(env, res, "edgeHeight", gEdgeHeight);
  napi_set_named_property(env, res, "lastClampedFrame", CreateRectObject(env, gLastClampedFrame));
  napi_set_named_property(env, res, "lastOriginalFrame", CreateRectObject(env, gLastOriginalFrame));
  return res;
}

static napi_value Init(napi_env env, napi_value exports) {
  napi_property_descriptor props[] = {
      {"install", nullptr, InstallHook, nullptr, nullptr, nullptr, napi_default, nullptr},
      {"refresh", nullptr, RefreshHook, nullptr, nullptr, nullptr, napi_default, nullptr},
      {"getState", nullptr, GetState, nullptr, nullptr, nullptr, napi_default, nullptr},
  };
  napi_define_properties(env, exports, sizeof(props) / sizeof(props[0]), props);
  return exports;
}

}  // namespace

NAPI_MODULE(NODE_GYP_MODULE_NAME, Init)
