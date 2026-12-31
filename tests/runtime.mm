//
//  runtime.mm — 用真实 ObjC 运行时验证通配 hook
//
//  覆盖四件事：
//    1. 类名带 IAP 关键字 → 命中
//    2. 类名不带关键字、但父类带 → 仍然命中（通配的核心）
//    3. 父类命中后，子类自己重写的实现也要被替换（不是靠继承蒙过去）
//    4. 与 IAP 无关的类 → 不许被改
//
//  编译（macOS）：
//    xcrun clang++ -fobjc-arc -framework Foundation runtime.mm -o runtime-test
//
#import <Foundation/Foundation.h>
#import <objc/message.h>
#import <objc/runtime.h>
#include <assert.h>
#import "../InfuseBypass/InfuseBypass.mm"

static BOOL originallyFalse(id self, SEL selector) { return NO; }
static BOOL originallyTrue(id self, SEL selector) { return YES; }

static BOOL callBOOL(id object, const char *selector) {
    return ((BOOL (*)(id, SEL))objc_msgSend)(object, sel_registerName(selector));
}

static Class makeClass(const char *name, Class superclass, const char *selector, IMP imp) {
    Class cls = objc_allocateClassPair(superclass ?: NSObject.class, name, 0);
    assert(cls);
    if (selector) {
        class_addMethod(cls, sel_registerName(selector), imp, "B@:");
    }
    objc_registerClassPair(cls);
    return cls;
}

int main() {
    @autoreleasepool {
        // ---- 1. 基类：名字带关键字 ----
        Class base = makeClass("FCInAppPurchaseServiceBase", Nil, "iapVersionStatus", (IMP)originallyFalse);

        // ---- 2. 子类名字故意不带关键字，靠父类链命中；且自己重写实现 ----
        Class disguised = makeClass("MyCustomBillingThing", base, "iapVersionStatus", (IMP)originallyFalse);

        // ---- 3. Swift 命名的类，覆盖另一个 selector ----
        Class swift = makeClass("_TtC6infuse31InAppPurchaseServiceFreemiumSK2", base,
                                "isFeaturePurchased:tillDate:", (IMP)originallyFalse);

        // ---- 4. 无关类，必须保持原样 ----
        Class unrelated = makeClass("UnrelatedPlayerThing", Nil, "iapVersionStatus", (IMP)originallyFalse);

        // 安装两次，验证幂等
        [InfuseBypass load];
        [InfuseBypass load];

        id baseObj = [base new];
        id disguisedObj = [disguised new];
        id swiftObj = [swift new];
        id unrelatedObj = [unrelated new];

        assert(callBOOL(baseObj, "iapVersionStatus") == YES);
        NSLog(@"base (name has keyword)                        -> hooked");

        assert(callBOOL(disguisedObj, "iapVersionStatus") == YES);
        NSLog(@"subclass (name clean, superclass has keyword)   -> hooked");

        BOOL tillDate = ((BOOL (*)(id, SEL, long long, id *))objc_msgSend)(
            swiftObj, sel_registerName("isFeaturePurchased:tillDate:"), 0, NULL);
        assert(tillDate == YES);
        NSLog(@"swift-named class isFeaturePurchased:tillDate:  -> hooked");

        assert(callBOOL(unrelatedObj, "iapVersionStatus") == NO);
        NSLog(@"unrelated class                                 -> untouched");

        // 子类必须是被「自己替换」，而不是恰好继承了父类已替换的 IMP
        Method own = class_getInstanceMethod(disguised, sel_registerName("iapVersionStatus"));
        assert(own != NULL);
        assert(method_getImplementation(own) == (IMP)IBTrue);
        NSLog(@"subclass owns the replacement IMP");

        NSLog(@"All wildcard hook assertions passed");

        // ---- App Group 容器 ----
        NSFileManager *manager = NSFileManager.defaultManager;
        NSString *group = [@"group.infusebypass.test."
                           stringByAppendingString:NSUUID.UUID.UUIDString];
        NSURL *container = [manager containerURLForSecurityApplicationGroupIdentifier:group];
        assert(container);
        for (NSString *directory in @[@"Library/Application Support",
                                      @"Library/Caches", @"Library/Preferences"]) {
            assert([manager fileExistsAtPath:
                    [[container URLByAppendingPathComponent:directory] path]]);
        }
        // 只删掉部分子目录，再次调用必须补回来
        NSURL *cache = [container URLByAppendingPathComponent:@"Library/Caches"];
        assert([manager removeItemAtURL:cache error:nil]);
        assert([manager containerURLForSecurityApplicationGroupIdentifier:group]);
        assert([manager fileExistsAtPath:cache.path]);
        // 路径穿越必须被拒绝
        assert([manager containerURLForSecurityApplicationGroupIdentifier:@"../escape"] == nil);
        assert([manager containerURLForSecurityApplicationGroupIdentifier:@""] == nil);
        assert([manager removeItemAtURL:container error:nil]);
        NSLog(@"Local cache storage and partial-directory recreation passed");
    }
    return 0;
}
