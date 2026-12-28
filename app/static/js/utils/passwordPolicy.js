/** The server applies the same rules in app/core/security.py. */
export const PASSWORD_RULES = {
    length: value => value.length >= 8 && value.length <= 100,
    letter: value => /\p{L}/u.test(value),
    digit: value => /[0-9]/.test(value),
};

export const isValidPassword = value => Object.values(PASSWORD_RULES).every(rule => rule(value));
