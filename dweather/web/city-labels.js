(() => {
  // Postal abbreviations are needed because the geocoder returns full state names.
  const states = {
    alabama: 'AL', alaska: 'AK', arizona: 'AZ', arkansas: 'AR', california: 'CA', colorado: 'CO',
    connecticut: 'CT', delaware: 'DE', 'district of columbia': 'DC', florida: 'FL', georgia: 'GA',
    hawaii: 'HI', idaho: 'ID', illinois: 'IL', indiana: 'IN', iowa: 'IA', kansas: 'KS', kentucky: 'KY',
    louisiana: 'LA', maine: 'ME', maryland: 'MD', massachusetts: 'MA', michigan: 'MI', minnesota: 'MN',
    mississippi: 'MS', missouri: 'MO', montana: 'MT', nebraska: 'NE', nevada: 'NV', 'new hampshire': 'NH',
    'new jersey': 'NJ', 'new mexico': 'NM', 'new york': 'NY', 'north carolina': 'NC', 'north dakota': 'ND',
    ohio: 'OH', oklahoma: 'OK', oregon: 'OR', pennsylvania: 'PA', 'rhode island': 'RI',
    'south carolina': 'SC', 'south dakota': 'SD', tennessee: 'TN', texas: 'TX', utah: 'UT',
    vermont: 'VT', virginia: 'VA', washington: 'WA', 'west virginia': 'WV', wisconsin: 'WI', wyoming: 'WY',
  };
  const abbreviations = new Set(Object.values(states));
  window.cityDisplayName = (name) => {
    if (typeof name !== 'string') return '';
    const parts = name.split(',').map(part => part.trim());
    if (parts.length < 3 || !/^(?:united states(?: of america)?|usa|us)$/i.test(parts.at(-1))) return name;
    const state = parts.at(-2);
    const code = states[state.toLowerCase()] || (abbreviations.has(state.toUpperCase()) ? state.toUpperCase() : null);
    return code && parts[0] ? `${parts[0]}, ${code}` : name;
  };
  window.cityChoiceNames = (choices) => {
    const names = choices.map(choice => cityDisplayName(choice.name));
    const counts = values => values.reduce((map, value) => {
      const key = value.toLocaleLowerCase();
      map.set(key, (map.get(key) || 0) + 1);
      return map;
    }, new Map());
    const initial = counts(names);
    const expanded = names.map((name, index) => {
      if (initial.get(name.toLocaleLowerCase()) < 2) return name;
      const parts = choices[index].name.split(',').map(part => part.trim());
      const detail = parts.slice(1, -2).filter(Boolean).join(', ');
      if (name !== choices[index].name && detail) return `${parts[0]}, ${detail}, ${name.split(',').at(-1).trim()}`;
      return name;
    });
    const final = counts(expanded);
    return expanded.map((name, index) => {
      if (final.get(name.toLocaleLowerCase()) < 2) return name;
      const id = String(choices[index].id);
      const kind = /^-?\d+(?:\.\d+)?,-?\d+(?:\.\d+)?$/.test(id) ? 'Coordinates' : 'Location';
      return `${name} · ${kind} ${id}`;
    });
  };
})();
