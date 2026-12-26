function handler(event) {
  var request = event.request;
  var path = request.uri;
  var lastSegment = path.substring(path.lastIndexOf('/') + 1);
  if ((request.method === 'GET' || request.method === 'HEAD') &&
      path !== '/api' && path.indexOf('/api/') !== 0 &&
      lastSegment.indexOf('.') === -1) {
    request.uri = '/index.html';
  }
  return request;
}
