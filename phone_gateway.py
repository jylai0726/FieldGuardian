import logging
from werkzeug.serving import run_simple
from farmguard.web import create_app
from farmguard.phone_gateway import PhoneGateway

if __name__=='__main__':
    logging.getLogger('werkzeug').setLevel(logging.ERROR)
    app=create_app({'PHONE_MODE':True,'PHONE_GATEWAY_ONLY':True,
                    'MODEL_AUTOLOAD':True,'ANALYSIS_BACKGROUND':True})
    run_simple('0.0.0.0',5001,PhoneGateway(app),threaded=True,use_reloader=False)
