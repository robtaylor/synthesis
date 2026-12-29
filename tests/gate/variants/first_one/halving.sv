module first_one (
    input logic [31:0] x,
    output logic [4:0] y,
    output logic none
);
    logic [15:0] a;
    logic [7:0] b;
    logic [3:0] c;
    logic [1:0] d;
    always_comb begin
        none = x == '0;
        y[4] = x[15:0] == '0 && !none;
        a = y[4] ? x[31:16] : x[15:0];
        y[3] = a[7:0] == '0 && !none;
        b = y[3] ? a[15:8] : a[7:0];
        y[2] = b[3:0] == '0 && !none;
        c = y[2] ? b[7:4] : b[3:0];
        y[1] = c[1:0] == '0 && !none;
        d = y[1] ? c[3:2] : c[1:0];
        y[0] = !d[0] && !none;
    end
endmodule
