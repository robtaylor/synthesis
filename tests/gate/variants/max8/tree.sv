module max8 (
    input logic [7:0][11:0] x,
    output logic [11:0] y
);
    logic [3:0][11:0] p;
    logic [1:0][11:0] q;
    always_comb begin
        for (int i = 0; i < 4; i++) p[i] = x[2*i] > x[2*i+1] ? x[2*i] : x[2*i+1];
        for (int i = 0; i < 2; i++) q[i] = p[2*i] > p[2*i+1] ? p[2*i] : p[2*i+1];
        y = q[0] > q[1] ? q[0] : q[1];
    end
endmodule
