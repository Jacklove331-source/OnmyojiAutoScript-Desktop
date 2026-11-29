import 'dart:convert';
import 'dart:typed_data';

/// Signature verification callback backed by a pinned trusted public key.
/// SHA-256 alone proves integrity, NOT publisher authenticity (see 方案纠错与实施约束.md).
typedef ManifestSignatureVerifier = bool Function(
  Uint8List canonicalPayload,
  String signatureBase64,
  String keyId,
);

class UpdateManifest {
  final String version;
  final String packageUrl;
  final String sha256Hex;
  final int sizeBytes;
  final String keyId;
  final String signatureBase64;

  const UpdateManifest({
    required this.version,
    required this.packageUrl,
    required this.sha256Hex,
    required this.sizeBytes,
    required this.keyId,
    required this.signatureBase64,
  });

  factory UpdateManifest.fromJson(Map<String, dynamic> json) => UpdateManifest(
        version: json['version']?.toString() ?? '',
        packageUrl: json['package_url']?.toString() ?? '',
        sha256Hex: (json['sha256']?.toString() ?? '').toLowerCase(),
        sizeBytes: (json['size_bytes'] as num?)?.toInt() ?? 0,
        keyId: json['key_id']?.toString() ?? '',
        signatureBase64: json['signature']?.toString() ?? '',
      );

  /// Canonical JSON bytes signed by the release publisher.
  Uint8List canonicalPayloadBytes() {
    final map = <String, Object>{
      'key_id': keyId,
      'package_url': packageUrl,
      'sha256': sha256Hex,
      'size_bytes': sizeBytes,
      'version': version,
    };
    return Uint8List.fromList(utf8.encode(jsonEncode(map)));
  }
}

class UpdateVerificationResult {
  final bool ok;
  final String reason;
  const UpdateVerificationResult.ok()
      : ok = true,
        reason = 'verified';
  const UpdateVerificationResult.rejected(this.reason) : ok = false;
}

/// Pure-Dart RFC-6234 SHA-256 + pinned-key manifest verifier + archive path guard.
/// Never auto-executes updates on production installations.
class SignedUpdateVerifier {
  final Set<String> pinnedKeyIds;
  final ManifestSignatureVerifier signatureVerifier;

  const SignedUpdateVerifier({
    required this.pinnedKeyIds,
    required this.signatureVerifier,
  });

  UpdateVerificationResult verifyManifest(UpdateManifest manifest) {
    if (manifest.version.isEmpty || manifest.packageUrl.isEmpty) {
      return const UpdateVerificationResult.rejected('missing_manifest_fields');
    }
    if (!RegExp(r'^[0-9a-f]{64}$').hasMatch(manifest.sha256Hex)) {
      return const UpdateVerificationResult.rejected('invalid_sha256_format');
    }
    if (manifest.sizeBytes <= 0) {
      return const UpdateVerificationResult.rejected('invalid_size_bytes');
    }
    if (manifest.keyId.isEmpty || !pinnedKeyIds.contains(manifest.keyId)) {
      return const UpdateVerificationResult.rejected('untrusted_key_id');
    }
    if (manifest.signatureBase64.isEmpty) {
      return const UpdateVerificationResult.rejected('missing_signature');
    }
    final ok = signatureVerifier(
      manifest.canonicalPayloadBytes(),
      manifest.signatureBase64,
      manifest.keyId,
    );
    if (!ok) {
      return const UpdateVerificationResult.rejected('invalid_signature');
    }
    return const UpdateVerificationResult.ok();
  }

  UpdateVerificationResult verifyPackageBytes(
    UpdateManifest manifest,
    Uint8List payloadBytes,
  ) {
    final mCheck = verifyManifest(manifest);
    if (!mCheck.ok) return mCheck;
    if (payloadBytes.length != manifest.sizeBytes) {
      return const UpdateVerificationResult.rejected('size_mismatch');
    }
    final actual = sha256Hex(payloadBytes);
    if (actual != manifest.sha256Hex) {
      return const UpdateVerificationResult.rejected('sha256_mismatch');
    }
    return const UpdateVerificationResult.ok();
  }

  /// Validates archive entry relative paths to block zip-slip / drive traversal.
  static bool isSafeArchiveEntryPath(String entryPath) {
    if (entryPath.isEmpty) return false;
    final normalized = entryPath.replaceAll('\\', '/');
    if (normalized.startsWith('/') || normalized.startsWith('//')) return false;
    if (RegExp(r'^[A-Za-z]:').hasMatch(normalized)) return false;
    final segments = normalized.split('/');
    for (final seg in segments) {
      if (seg == '..' || seg.contains('\x00')) return false;
    }
    return true;
  }

  /// Pure-Dart RFC-6234 SHA-256 hex digest (zero external package dependency).
  static String sha256Hex(Uint8List data) {
    const k = <int>[
      0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
      0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
      0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
      0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
      0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
      0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
      0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
      0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
    ];
    int h0 = 0x6a09e667;
    int h1 = 0xbb67ae85;
    int h2 = 0x3c6ef372;
    int h3 = 0xa54ff53a;
    int h4 = 0x510e527f;
    int h5 = 0x9b05688c;
    int h6 = 0x1f83d9ab;
    int h7 = 0x5be0cd19;

    int rotr(int x, int n) => ((x & 0xffffffff) >>> n) | ((x << (32 - n)) & 0xffffffff);

    final bitLen = data.length * 8;
    final padLen = ((56 - (data.length + 1) % 64) + 64) % 64;
    final total = data.length + 1 + padLen + 8;
    final buf = Uint8List(total);
    buf.setAll(0, data);
    buf[data.length] = 0x80;
    final bd = ByteData.sublistView(buf);
    bd.setUint32(total - 8, (bitLen ~/ 0x100000000) & 0xffffffff);
    bd.setUint32(total - 4, bitLen & 0xffffffff);

    final w = Uint32List(64);
    for (int offset = 0; offset < total; offset += 64) {
      for (int i = 0; i < 16; i++) {
        w[i] = bd.getUint32(offset + i * 4);
      }
      for (int i = 16; i < 64; i++) {
        final s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
        final s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
        w[i] = (w[i - 16] + s0 + w[i - 7] + s1) & 0xffffffff;
      }
      int a = h0, b = h1, c = h2, d = h3, e = h4, f = h5, g = h6, h = h7;
      for (int i = 0; i < 64; i++) {
        final s1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
        final ch = (e & f) ^ ((~e & 0xffffffff) & g);
        final temp1 = (h + s1 + ch + k[i] + w[i]) & 0xffffffff;
        final s0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
        final maj = (a & b) ^ (a & c) ^ (b & c);
        final temp2 = (s0 + maj) & 0xffffffff;
        h = g;
        g = f;
        f = e;
        e = (d + temp1) & 0xffffffff;
        d = c;
        c = b;
        b = a;
        a = (temp1 + temp2) & 0xffffffff;
      }
      h0 = (h0 + a) & 0xffffffff;
      h1 = (h1 + b) & 0xffffffff;
      h2 = (h2 + c) & 0xffffffff;
      h3 = (h3 + d) & 0xffffffff;
      h4 = (h4 + e) & 0xffffffff;
      h5 = (h5 + f) & 0xffffffff;
      h6 = (h6 + g) & 0xffffffff;
      h7 = (h7 + h) & 0xffffffff;
    }

    String hex32(int v) => (v & 0xffffffff).toRadixString(16).padLeft(8, '0');
    return '${hex32(h0)}${hex32(h1)}${hex32(h2)}${hex32(h3)}'
        '${hex32(h4)}${hex32(h5)}${hex32(h6)}${hex32(h7)}';
  }
}
