function decode(value) {
    const base64 = value.replaceAll('-', '+').replaceAll('_', '/');
    return Uint8Array.from(atob(base64), char => char.charCodeAt(0));
}

function encode(value) {
    return btoa(String.fromCharCode(...new Uint8Array(value)))
        .replaceAll('+', '-').replaceAll('/', '_').replace(/=+$/, '');
}

function credentials(items) {
    return items?.map(item => ({ ...item, id: decode(item.id) }));
}

export async function getPasskey(options, register = false) {
    const { PublicKeyCredential: key } = window;
    if (!key || !navigator.credentials) throw new Error('PASSKEY_UNAVAILABLE');
    const parse = register ? key.parseCreationOptionsFromJSON : key.parseRequestOptionsFromJSON;
    let publicKey;
    if (parse) {
        publicKey = parse.call(key, options);
    } else {
        publicKey = { ...options, challenge: decode(options.challenge) };
        if (register) {
            publicKey.user = { ...options.user, id: decode(options.user.id) };
            publicKey.excludeCredentials = credentials(options.excludeCredentials);
        } else {
            publicKey.allowCredentials = credentials(options.allowCredentials);
        }
    }
    const credential = await navigator.credentials[register ? 'create' : 'get']({ publicKey });
    if (!credential) throw new Error('PASSKEY_INVALID');
    if (credential.toJSON) return credential.toJSON();

    const { response } = credential;
    const fields = register ? ['clientDataJSON', 'attestationObject'] :
        ['clientDataJSON', 'authenticatorData', 'signature', 'userHandle'];
    return {
        id: credential.id, rawId: encode(credential.rawId), type: credential.type,
        response: Object.fromEntries(fields.map(field => [field, response[field] ? encode(response[field]) : null])),
        clientExtensionResults: credential.getClientExtensionResults(),
    };
}
