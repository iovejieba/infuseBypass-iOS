# Infuse iOS IPA workflow (wildcard hooks)

Standalone iOS port of the tvOS patcher, kept in its own repository so the two
platforms never share build settings or validation rules. Supply your own
**decrypted iOS Infuse IPA**. The GitHub Action builds the arm64 framework,
injects it into the executable named by `Info.plist`, and returns
**`Infuse_patched_unsigned.ipa` as a direct release asset**.

The output is unsigned. **Sign and install it locally with [Sideloadly](https://sideloadly.io/)**
(or Xcode), using your own Apple ID and provisioning profile. A valid signature
is still required to install on a device. The workflow cannot turn an encrypted
App Store download or a tvOS app into a working iOS app.

Companion tvOS repo: `infuseBypass` (separate; tvOS SDK, tvOS validation,
tvOS-only).

---

## Wildcard hooks

Same runtime approach as the tvOS repo — enumerate the ObjC class table instead
of hardcoding one class name per Infuse release:

```objc
objc_getClassList()
  └─ IBIsIAPFamily(cls)                // class name or superclass chain contains
       │                               //   inapppurchase | iapservice | purchaseservice
       └─ class_copyMethodList(cls)    // only methods this class itself implements
            └─ iapVersionStatus / isFeaturePurchased:tillDate: / isFeaturePurchased:
                 └─ class_addMethod, else method_setImplementation
```

`IBReplace()` uses `class_addMethod` + `method_setImplementation` instead of
`method_exchangeImplementations`, because upstream exchanged the same
replacement method for two different classes and the second exchange silently
cancelled the first hook.

### Verified coverage (iOS)

| selector | iOS 8.1.9 | iOS 8.5.13 |
|---|---|---|
| `iapVersionStatus` | Base, Freemium | Base, **Enterprise**, **FreemiumSK2** |
| `isFeaturePurchased:tillDate:` | Base, Dummy, Freemium | Base, Dummy, **Enterprise**, **FreemiumSK2** |
| `isFeaturePurchased:` | Base | Base |

Classes hit on iOS 8.5.13 (`scripts/check_ipa.py`):

```
FCInAppPurchaseServiceBase
FCInAppPurchaseServiceDummy
_TtC6infuse30InAppPurchaseServiceEnterprise
_TtC6infuse31InAppPurchaseServiceFreemiumSK2
```

The method sets of those four classes are identical to tvOS 8.5.13
(`class_copyMethodList` diff is empty) and the type encodings match:
`iapVersionStatus` is `q16@0:8`, `isFeaturePurchased:tillDate:` is
`B32@0:8q16^@24`, `isFeaturePurchased:` is `B24@0:8q16`.

```bash
python3 scripts/check_ipa.py "Infuse (iOS)_8.5.13.ipa"
```

`IAP`-only helper classes (`FCIAPGUIHelper`, `FCIAPHelper`, …) do not implement
these selectors and are not matched by the family keywords, so they are not
touched. The selector `isFeaturePurchased:iapReceipt:tillDate:` shows up in the
old jailbreak tweak's strings but is **absent** from the 8.5.13 binary — it is
not needed.

The workflow runs coverage before building, so an Infuse release that renames
or removes the selectors fails loudly instead of producing a silently useless
IPA.

---

## Upload through GitHub

1. In this repo, open **Releases → Draft a new release**. Set the tag to `ipa-input`
   and upload your own iOS IPA as an asset. **Save draft.**
2. Keep the release a draft: publishing it in a public repo makes the uploaded
   IPA public. Draft releases are restricted to collaborators with push access.
3. Open **Actions → Patch uploaded iOS IPA → Run workflow** on `main`.
4. Select `release`, enter `ipa-input`, and the **exact asset filename**, including
   `.ipa`. Optionally enter its SHA-256 checksum.
5. On success, open the **output draft release link in the run summary** and download
   **`Infuse_patched_unsigned.ipa`** directly from its assets.

You can update the input draft with another IPA, or use a different draft/release
tag. Uploads are never committed to Git. Output releases are separate drafts
named `ipa-output-<run ID>-<attempt>`; the action does not replace your input.

## Upload through a file-sharing service

1. Upload your own decrypted iOS IPA to a service providing a **direct HTTPS
   download link**.
2. Run the same workflow, select `url`, and paste the link into `ipa_url`.
3. Download the final `.ipa` from the output draft release linked in the summary.

The URL must return the actual file without login, cookies, a password form, an
HTML preview, or a confirmation page. Redirects to other public HTTPS addresses
are supported. For a Dropbox share link, use `dl=1`. Links that expire must stay
valid until the job downloads. Inputs are capped at 2 GiB.

For a private or signed download URL, add a repository Actions secret named
**`IPA_DOWNLOAD_URL`**, select `url`, and leave `ipa_url` empty.

## iOS signing and installation

1. Download `Infuse_patched_unsigned.ipa` from the output draft release.
2. Load the IPA into Sideloadly (or another signer) with your own Apple ID and an
   iOS provisioning profile. The signer must re-sign the app **and all embedded
   frameworks**.
3. Do not add the bypass framework again — the action already injected it.
4. Your device must run at least the **Minimum iOS** shown in the run summary
   (8.5.13 requires iOS 18.0; the injected framework targets iOS 15.0).

iOS Infuse 8.5.13 ships **no** `PlugIns` app extensions. App extensions, if a
future build adds them, are removed by default to keep signing simple; use
`keep_extensions` only when your signer can provision and re-sign every extension.

The hooks disable CloudKit access and redirect the App Group container to the
app's `Library/Caches/ApplicationGroupContainers` directory (iOS Infuse only
references `group.com.firecore.shared`), so iCloud sync and real shared app
groups are unavailable for the sideloaded build.

## Validation and compatibility

The workflow checks:

- A real iOS device app (`iPhoneOS`, `UIDeviceFamily` 1 or 2, `com.firecore.infuse`),
  a generic arm64 executable (platform 2), and a valid minimum OS (>= 15.0).
  `minos` values at or above `100.0.0` are treated as "unset" sentinels, because
  FirebaseAnalytics and GoogleAppMeasurement ship exactly that.
- Every embedded Mach-O for encryption. An encrypted input fails with a clear
  error; there is no decryption step.
- Wildcard hook coverage (see above).
- Previously injected `InfusePlus.dylib` and `CydiaSubstrate.framework` are
  removed before installing the native framework. Removal requires trailing
  executable dependencies with no symbol imports into them. Apple's `dyld_info`
  checks that the app's imports remain identical. Other incompatible embedded
  libraries still fail validation. Use a clean IPA if an old tweak cannot be
  removed safely.
- Safe ZIP paths, duplicate entries, and file types; symlinks and special files
  are rejected.
- Old binary signatures, signature directories, and provisioning profiles are
  removed before local re-signing.
- Exactly one load command for the embedded arm64 iOS framework; the insertion
  tool refuses overwriting nonempty header padding.
- ZIP checksums, executable permissions, and a second inspection of the
  **re-extracted output IPA**.

The output draft also contains a JSON report and SHA-256 checksum. The action
does not publish a release, upload an IPA elsewhere, or execute the supplied app
on the runner.

### Field verification

Reported by the operator on a physical iOS device (2027-01-01), Infuse 8.5.13:

| Check | Result |
|---|---|
| Sideload the output IPA | pass |
| App launches on iOS | pass |
| **Pro unlocked** | **pass** |

Pro activating is the claim that matters: it means the replaced selectors are
the ones the app actually reads its entitlement from, not just that the bundle
installs.

To check on a new build: watch the log for
`[InfuseBypass] wildcard pass done, N method(s) replaced` (`N == 0` means the
family scan found nothing), then open a Pro-only feature without a purchase.

## CI and local development

`Validate iOS patcher` runs input-rejection tests, lints the hook source, builds
the real iOS framework, exercises the wildcard hooks against the real ObjC
runtime (including a subclass whose own name has no IAP keyword), and patches a
synthetic iOS app. The smoke test removes signatures, checks extension handling,
re-signs the modified executable/framework with macOS `codesign`, verifies the
signatures, and checks that repeating a patch does not duplicate its load
command.

On a Mac with Xcode and the iOS SDK:

```bash
python3 -m unittest discover -s tests -v
python3 tests/lint_objc.py
bash scripts/build.sh
python3 tests/smoke.py
python3 scripts/ipa.py \
  --ipa /path/to/your/Infuse.ipa \
  --work /tmp/infuse-ipa-work \
  --framework build/products/Release-iphoneos/InfuseBypass.framework \
  --insert-dylib "$PWD/build/tools/insert_dylib" \
  --output dist/Infuse_patched_unsigned.ipa
```

### Without a Mac

`scripts/local_patch.py` runs the whole injection path on Windows/Linux using
pure Python replacements for `insert_dylib` and `codesign`:

```bash
python3 scripts/make_stub_dylib.py --out /tmp/stubfw/InfuseBypass.framework/InfuseBypass
python3 scripts/local_patch.py \
  --ipa "Infuse (iOS)_8.5.13.ipa" \
  --framework /tmp/stubfw/InfuseBypass.framework \
  --output /tmp/out/Infuse_patched_stub.ipa
```

The stub dylib carries no hook code — it only proves the injection and packaging
path. A real build needs Xcode (the GitHub Action does it on a macOS runner).

Use a fresh work directory. `build.sh` builds
[tyilo/insert_dylib](https://github.com/tyilo/insert_dylib) at the pinned commit
`eb7278162af8fcc372e7f2946a2dee6a386b17d8`.

---

## Files

```
InfuseBypass/InfuseBypass.mm     wildcard hook implementation
tests/runtime.mm                 ObjC runtime test for the wildcard scan
tests/lint_objc.py               static checks (no clang needed)
tests/test_ipa.py                input validation / unsafe input rejection
tests/test_local_patch.py        signature-stripping regression
scripts/objc_index.py            Mach-O ObjC parser (chained fixups)
scripts/check_ipa.py             hook coverage straight from an IPA
scripts/validate_wildcard.py     same check for an extracted binary
scripts/insert_dylib.py          pure-Python LC_LOAD_DYLIB insertion
scripts/make_stub_dylib.py       minimal arm64 iOS dylib for path testing
scripts/local_patch.py           end-to-end patch without macOS
```

## Limits

- The wildcard scan survives **renames**, not **rewritten logic**. If a future
  build stops deriving entitlements from `iapVersionStatus`, no amount of name
  matching helps.
- `iapVersionStatus` is `NSInteger` (`q16@0:8`) and `isFeaturePurchased:` is
  `BOOL`; the replacements return `long long` so both ABI reads see `1`.
- `_TtC6infuse30InAppPurchaseServiceEnterprise` already returns `mov w0, #1; ret`
  in 8.5.13, so replacing it is a no-op in practice.
- Only tested offline against iOS 8.1.9 and 8.5.13 binaries.
