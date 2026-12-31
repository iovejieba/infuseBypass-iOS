//
//  InfuseBypass.mm — wildcard iOS bypass
//
//  上游写法是「一个 Infuse 版本硬编码一个类名」：
//      objc_getClass("FCInAppPurchaseServiceFreemium")                 // 8.0 ~ 8.4.x
//      objc_getClass("_TtC6infuse31InAppPurchaseServiceFreemiumSK2")   // 8.5.x
//  8.5 把 Freemium 从 ObjC 类重写成 Swift 类，硬编码必然失效。
//
//  这里改成运行时枚举 ObjC 类表，按「selector + 父类链」匹配，不再猜类名。
//
//  Offline fixture hits (scripts/check_ipa.py):
//    iOS 8.1.9 : FCInAppPurchaseServiceBase / Dummy / Freemium
//    iOS 8.5.13 : FCInAppPurchaseServiceBase / Dummy /
//                  _TtC6infuse30InAppPurchaseServiceEnterprise /
//                  _TtC6infuse31InAppPurchaseServiceFreemiumSK2
//
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#import <objc/message.h>
#import <string.h>
#import <stdlib.h>

// 家族关键字：类名或父类链命中即纳入扫描
static const char *kFamilyKeys[] = {
    "inapppurchase",
    "iapservice",
    "purchaseservice",
};

// ---------------------------------------------------------------------------
// 幂等替换：先 class_addMethod，失败再改 IMP。
//
// 不用 method_exchangeImplementations：上游对两个类的同一个 selector 复用了
// 同一个替换方法，第二次 exchange 会把第一次的 original 换回替换槽，
// 于是第二个类拿到的是第一个类的原实现 —— 两个 hook 互相抵消。
// ---------------------------------------------------------------------------
static BOOL IBReplace(Class cls, SEL sel, IMP imp, const char *types) {
    if (!cls || !sel || !imp) return NO;
    if (!class_getInstanceMethod(cls, sel)) return NO;   // 该类没实现，跳过
    if (class_addMethod(cls, sel, imp, types)) return YES;
    Method own = class_getInstanceMethod(cls, sel);
    if (!own) return NO;
    method_setImplementation(own, imp);
    return YES;
}

// 返回类型统一用 long long：x0 写满 1，BOOL 调用方读 w0 得 1，
// NSInteger 调用方读 x0 也得 1，避免高位脏数据。
static long long IBTrue(id self, SEL _cmd) { return 1; }
static long long IBTrueTillDate(id self, SEL _cmd, long long feature, id *date) { return 1; }
static long long IBTrueFeature(id self, SEL _cmd, long long feature) { return 1; }

// 家族判定：类名或父类链里带 IAP 关键字
static BOOL IBIsIAPFamily(Class cls) {
    char lower[256];
    for (Class c = cls; c != Nil; c = class_getSuperclass(c)) {
        const char *n = class_getName(c);
        if (!n) continue;
        size_t len = strlen(n);
        if (len >= sizeof(lower)) len = sizeof(lower) - 1;
        for (size_t i = 0; i < len; i++) {
            char ch = n[i];
            lower[i] = (ch >= 'A' && ch <= 'Z') ? (char)(ch + 32) : ch;
        }
        lower[len] = '\0';
        for (size_t k = 0; k < sizeof(kFamilyKeys) / sizeof(*kFamilyKeys); k++) {
            if (strstr(lower, kFamilyKeys[k])) return YES;
        }
    }
    return NO;
}

// 只替换「类自己实现了」的方法：class_copyMethodList 不含继承
static int IBHookClass(Class cls) {
    unsigned int count = 0;
    Method *methods = class_copyMethodList(cls, &count);
    if (!methods) return 0;

    int hooked = 0;
    for (unsigned int i = 0; i < count; i++) {
        const char *name = sel_getName(method_getName(methods[i]));
        if (!name) continue;

        IMP imp = NULL;
        if (strcmp(name, "iapVersionStatus") == 0) {
            imp = (IMP)IBTrue;
        } else if (strcmp(name, "isFeaturePurchased:tillDate:") == 0) {
            imp = (IMP)IBTrueTillDate;
        } else if (strcmp(name, "isFeaturePurchased:") == 0) {
            imp = (IMP)IBTrueFeature;
        }
        if (!imp) continue;

        const char *types = method_getTypeEncoding(methods[i]);
        if (IBReplace(cls, method_getName(methods[i]), imp, types)) {
            NSLog(@"[InfuseBypass] hooked -[%s %s] types=%s",
                  class_getName(cls), name, types ? types : "?");
            hooked++;
        }
    }
    free(methods);
    return hooked;
}

// ---------------------------------------------------------------------------
// App Group 容器重定向（Sideload 没有 group entitlement，必须落到沙盒内）
// 统一放 Library/Caches（app 沙盒内，不需要额外 entitlement）。
// ---------------------------------------------------------------------------
static NSURL *IBContainerURL(id self, SEL _cmd, NSString *groupIdentifier) {
    if (!groupIdentifier.length ||
        [groupIdentifier containsString:@"/"] ||
        [groupIdentifier isEqualToString:@"."] ||
        [groupIdentifier isEqualToString:@".."]) {
        return nil;
    }
    NSFileManager *fm = [NSFileManager defaultManager];
    NSURL *cache = [[fm URLsForDirectory:NSCachesDirectory
                               inDomains:NSUserDomainMask] firstObject];
    if (!cache) return nil;

    NSURL *root = [cache URLByAppendingPathComponent:@"ApplicationGroupContainers"
                                          isDirectory:YES];
    NSURL *container = [root URLByAppendingPathComponent:groupIdentifier
                                             isDirectory:YES];
    // 逐级重建：系统可能只清掉了其中一部分
    NSArray *subs = @[@"", @"Library/Application Support",
                      @"Library/Caches", @"Library/Preferences"];
    for (NSString *sub in subs) {
        NSURL *dir = sub.length
            ? [container URLByAppendingPathComponent:sub isDirectory:YES]
            : container;
        NSError *err = nil;
        if (![fm createDirectoryAtURL:dir
          withIntermediateDirectories:YES
                           attributes:nil
                                error:&err]) {
            NSLog(@"[InfuseBypass] app-group mkdir failed: %@", err);
            return nil;
        }
    }
    return container;
}

static id IBDefaultContainer(id self, SEL _cmd) { return nil; }
static id IBContainerWithID(id self, SEL _cmd, NSString *ident) { return nil; }

@interface InfuseBypass : NSObject
@end

@implementation InfuseBypass

+ (void)load {
    NSLog(@"[InfuseBypass] init (wildcard build)");

    // ---- 1. 通配扫描 IAP 家族 ----
    int numClasses = objc_getClassList(NULL, 0);
    int totalHooked = 0;
    if (numClasses > 0) {
        Class *classes = (Class *)malloc(sizeof(Class) * (size_t)numClasses);
        if (classes) {
            numClasses = objc_getClassList(classes, numClasses);
            for (int i = 0; i < numClasses; i++) {
                Class cls = classes[i];
                if (!cls || !IBIsIAPFamily(cls)) continue;
                totalHooked += IBHookClass(cls);
            }
            free(classes);
        }
    }
    NSLog(@"[InfuseBypass] wildcard pass done, %d method(s) replaced", totalHooked);

    // ---- 2. 兜底：老 ObjC 类名（8.0 ~ 8.4.x），防家族关键字漏判 ----
    Class legacy = objc_getClass("FCInAppPurchaseServiceFreemium");
    if (legacy) {
        SEL s = NSSelectorFromString(@"iapVersionStatus");
        Method m = class_getInstanceMethod(legacy, s);
        if (m && IBReplace(legacy, s, (IMP)IBTrue, method_getTypeEncoding(m))) {
            totalHooked++;
        }
    }

    // ---- 3. App Group / CloudKit ----
    Class fm = objc_getClass("NSFileManager");
    if (fm) {
        SEL s = @selector(containerURLForSecurityApplicationGroupIdentifier:);
        Method m = class_getInstanceMethod(fm, s);
        if (m) IBReplace(fm, s, (IMP)IBContainerURL, method_getTypeEncoding(m));
    }
    Class ck = objc_getClass("CKContainer");
    if (ck) {
        Class meta = object_getClass(ck);
        Method m1 = class_getClassMethod(ck, @selector(defaultContainer));
        if (m1) IBReplace(meta, @selector(defaultContainer),
                          (IMP)IBDefaultContainer, method_getTypeEncoding(m1));
        Method m2 = class_getClassMethod(ck, @selector(containerWithIdentifier:));
        if (m2) IBReplace(meta, @selector(containerWithIdentifier:),
                          (IMP)IBContainerWithID, method_getTypeEncoding(m2));
    }
}

@end
