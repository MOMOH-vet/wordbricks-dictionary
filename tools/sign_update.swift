// Release host only. Compile once outside the checkout and retain that executable.
// The private key stays in the owner's macOS Keychain. This tool never uploads.
import Foundation
import Security

let tag = Data("uz.vetka.wordbricks.release.v1".utf8)
let keyType = kSecAttrKeyTypeRSA
let bits = 3072
func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(1)
}
let query: [CFString:Any] = [
    kSecClass:kSecClassKey, kSecAttrKeyType:keyType, kSecAttrKeyClass:kSecAttrKeyClassPrivate,
    kSecAttrApplicationTag:tag, kSecReturnRef:true
]
var found: CFTypeRef?
let status = SecItemCopyMatching(query as CFDictionary, &found)
let args = CommandLine.arguments
var error: Unmanaged<CFError>?
let secret: SecKey
if status == errSecSuccess {
    secret = found as! SecKey
} else if status == errSecItemNotFound && args.count == 2 && args[1] == "init" {
    let options:[CFString:Any] = [
        kSecAttrKeyType:keyType, kSecAttrKeySizeInBits:bits,
        kSecPrivateKeyAttrs:[kSecAttrIsPermanent:true, kSecAttrIsExtractable:false,
                             kSecAttrApplicationTag:tag, kSecAttrLabel:"WordBricks SDK Releases v1"] as [CFString:Any]
    ]
    guard let key = SecKeyCreateRandomKey(options as CFDictionary,&error) else { fail("Key creation failed") }
    secret = key
} else { fail("Missing release key or Keychain unavailable (\(status))") }
if args.count == 2 && args[1] == "init" {
    guard let key = SecKeyCopyPublicKey(secret), let data = SecKeyCopyExternalRepresentation(key,&error)
        else { fail("Cannot export public key") }
    print((data as Data).base64EncodedString())
} else if args.count == 2 && args[1] == "sign" {
    let input = FileHandle.standardInput.readDataToEndOfFile()
    guard input.count < 512 && input.starts(with:Data("WordBricks desktop release v1\n".utf8)) else {fail("Wrong input")}
    guard let signature = SecKeyCreateSignature(secret,.rsaSignatureMessagePKCS1v15SHA256,input as CFData,&error)
        else { fail("Signing failed") }
    print((signature as Data).base64EncodedString())
} else { fail("Specify init or sign") }
