const base = require('./app.json').expo;
module.exports = ({ config }) => ({
  ...base,
  ...config,
  plugins: [
    ...base.plugins,
    ...(process.env.GOOGLE_MAPS_API_KEY
      ? [['react-native-maps', { androidGoogleMapsApiKey: process.env.GOOGLE_MAPS_API_KEY }]]
      : []),
  ],
});
